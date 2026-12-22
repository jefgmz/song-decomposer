"""ArrangementMap: what plays in every bar, where the sections are and which transition tricks are used.

Bar-level reading of the stems, the way a producer scans an arrangement view:

1. Per-bar features: K-weighted loudness of every stem and of the mix, kick / hats / snare / percussion
   density (from the voiced drum hits), spectral centroid of "other" (filter sweeps),
   high-band flatness (noise risers) and downbeat brightness (impacts).
2. Layer activity 0..1 per stem, relative to that stem's own loud bars and gated by audibility in the mix.
3. Phrase length (4/8/16 bars) from where feature changes concentrate relative to bar 0.
4. Sections by dynamic programming over per-bar feature vectors: within-section variance + a penalty
   per section + a cost for boundaries off the phrase grid. Minimum section length 4 bars.
5. Labels: club grammar (intro / build / drop / breakdown / outro) when vocals are a minor layer, song
   grammar (verse / prechorus / chorus / bridge) when they lead.
6. Transitions at section boundaries: kick out, drum fill, riser, filter sweep, impact, drop, stop.

Contract: docs/api.md §2 (`arrangement`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel
from scipy.ndimage import maximum_filter1d

from decomposer import i18n
from decomposer.analyzers.bars import bar_starts
from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.separation import Stems
from decomposer.audio import Audio
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    register,
)
from decomposer.core.measure import clamp01

STEMS: tuple[str, ...] = ("drums", "bass", "vocals", "other")
SectionLabel = Literal[
    "intro",
    "build",
    "drop",
    "breakdown",
    "outro",
    "verse",
    "prechorus",
    "chorus",
    "bridge",
    "section",
]
TransitionKind = Literal["kick_out", "drum_fill", "riser", "filter_sweep", "impact", "drop", "stop"]

# Display names, (English, Spanish): read them with label_name, form_word and stem_name.
LABEL_NAMES: dict[str, tuple[str, str]] = {
    "intro": ("Intro", "Intro"),
    "build": ("Build", "Build"),
    "drop": ("Drop", "Drop"),
    "breakdown": ("Breakdown", "Breakdown"),
    "outro": ("Outro", "Outro"),
    "verse": ("Verse", "Verso"),
    "prechorus": ("Pre-chorus", "Pre-estribillo"),
    "chorus": ("Chorus", "Estribillo"),
    "bridge": ("Bridge", "Puente"),
    "section": ("Section", "Sección"),
}
FORM_WORDS: dict[str, tuple[str, str]] = {
    "intro": ("intro", "intro"),
    "build": ("build", "build"),
    "drop": ("drop", "drop"),
    "breakdown": ("breakdown", "breakdown"),
    "outro": ("outro", "outro"),
    "verse": ("verse", "verso"),
    "prechorus": ("pre", "pre"),
    "chorus": ("chorus", "estribillo"),
    "bridge": ("bridge", "puente"),
    "section": ("section", "sección"),
}
STEM_NAMES: dict[str, tuple[str, str]] = {
    "drums": ("drums", "batería"),
    "bass": ("bass", "bajo"),
    "vocals": ("vocals", "voces"),
    "other": ("other", "otros"),
}


def label_name(label: str) -> str:
    return i18n.pick(*LABEL_NAMES[label])


def form_word(label: str) -> str:
    return i18n.pick(*FORM_WORDS[label])


def stem_name(stem: str) -> str:
    return i18n.pick(*STEM_NAMES[stem])


def part_marker(part: int) -> str:
    """ " (part 2)": the second half of a section split in two."""
    return i18n.t(" (part {n})", " ({n}ª parte)", n=part)


# Labels that are never numbered: there is one of each, even if split in parts.
UNNUMBERED = ("intro", "outro")


# ---------------------------------------------------------------- report models


class Layers(BaseModel):
    drums: float
    bass: float
    vocals: float
    other: float


class BarInfo(BaseModel):
    index: int
    start_s: float
    end_s: float
    energy: float
    layers: Layers
    kick: bool


class Section(BaseModel):
    index: int
    label: SectionLabel
    name: str
    start_bar: int
    end_bar: int  # exclusive
    start_s: float
    end_s: float
    energy: float
    confidence: float
    layers_in: list[str]
    layers_out: list[str]
    # Bars where something changes inside the section (a vocal enters, the hats drop out) without it
    # becoming another section: what used to be "Drop 2 (part 2)".
    variations: list[int] = []


class Transition(BaseModel):
    bar: int
    time_s: float
    kind: TransitionKind
    description: str
    confidence: float


class ArrangementReport(BaseModel):
    bars: list[BarInfo]
    sections: list[Section]
    transitions: list[Transition]
    phrase_bars: int
    form: str
    energy_curve: list[float]


class ArrangementConfig(AnalyzerConfig):
    n_fft: int = 2048
    hop: int = 1024
    # Layer activity: 0 when a stem is this far below its own loud bars...
    activity_range_db: float = 24.0
    # ... and when it is this far below the mix in that bar (Demucs bleed, inaudible).
    audible_below_mix_db: float = 32.0
    min_section_bars: int = 4
    section_penalty: float = 2.5
    # Extra cost of a boundary off the phrase grid: on half a phrase, on 4 bars, anywhere else.
    off_phrase_cost: tuple[float, float, float] = (0.3, 2.5, 6.0)
    # Vocals lead (song grammar) when they carry this share of the non-drum loudness...
    song_vocal_share: float = 0.3
    # ... and sound in this fraction of bars.
    song_vocal_presence: float = 0.35


# ---------------------------------------------------------------- spectral features per bar

BAND_EDGES_HZ = np.array(
    [20, 40, 60, 90, 130, 200, 300, 450, 700, 1000, 1500, 2200, 3300, 5000, 7500, 11000, 16000]
)


def k_weight_power(freqs: np.ndarray) -> np.ndarray:
    """Power gain of an approximate ITU-R BS.1770 K-weighting: +4 dB shelf above ~1.5 kHz and a
    2nd-order high-pass at 38 Hz (RLB). Good to ~1 dB, plenty for bar-level loudness ratios."""
    f = np.maximum(np.asarray(freqs, dtype=float), 1e-3)
    shelf_db = 4.0 / (1.0 + (1500.0 / f) ** 2)
    hp = f**4 / (f**4 + 38.0**4)
    return 10 ** (shelf_db / 10) * hp


@dataclass
class SpectralBars:
    """Bar-level (and frame-level where needed) spectral summary of one signal."""

    kpow: np.ndarray  # (n_bars,) mean K-weighted power
    bands: np.ndarray  # (n_bars, n_bands) mean power per band of BAND_EDGES_HZ
    centroid: np.ndarray  # (n_bars,) Hz, power-weighted
    flatness: np.ndarray  # (n_bars,) spectral flatness 1-16 kHz, 0 tonal .. 1 white noise
    frame_kpow: np.ndarray  # (frames,) K-weighted power
    frame_times: np.ndarray  # (frames,) s
    frame_lohi: np.ndarray | None  # (frames, 2) power below 200 Hz and above 3.3 kHz


def _range_means(values: np.ndarray, bounds: np.ndarray) -> np.ndarray:
    """Mean of `values` (frames, ...) over the contiguous frame ranges [bounds[i], bounds[i+1])."""
    cs = np.concatenate([np.zeros((1, *values.shape[1:])), np.cumsum(values, axis=0)], axis=0)
    cnt = np.maximum(np.diff(bounds), 1).reshape(-1, *([1] * (values.ndim - 1)))
    return (cs[bounds[1:]] - cs[bounds[:-1]]) / cnt


def spectral_bars(
    x: np.ndarray,
    sr: int,
    edges: np.ndarray,
    n_fft: int = 2048,
    hop: int = 1024,
    lohi: bool = False,
) -> SpectralBars:
    import librosa

    spec = np.abs(
        librosa.stft(np.ascontiguousarray(x, dtype=np.float32), n_fft=n_fft, hop_length=hop)
    )
    p = (spec * spec).T  # (frames, bins)
    del spec
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    times = np.arange(p.shape[0]) * hop / sr
    bounds = np.searchsorted(times, edges)

    frame_k = p @ k_weight_power(freqs).astype(np.float32)
    lo_bins = np.minimum(np.searchsorted(freqs, BAND_EDGES_HZ[:-1]), len(freqs) - 1)
    band_frames = np.add.reduceat(p, lo_bins, axis=1)

    total = p.sum(axis=1)
    fsum = p @ freqs.astype(np.float32)
    hb = (freqs >= 1000) & (freqs <= 16000)
    ph = p[:, hb] + 1e-12
    flat = np.exp(np.mean(np.log(ph), axis=1)) / np.mean(ph, axis=1)
    loud = ph.sum(axis=1) > 1e-7 * max(float(np.median(ph.sum(axis=1))), 1e-12)
    flat = np.where(loud, flat, 0.0)

    fl = None
    if lohi:
        low = band_frames[:, BAND_EDGES_HZ[:-1] < 200].sum(axis=1)
        high = band_frames[:, BAND_EDGES_HZ[:-1] >= 3300].sum(axis=1)
        fl = np.stack([low, high], axis=1)

    tot_b = _range_means(total[:, None], bounds)[:, 0]
    return SpectralBars(
        kpow=_range_means(frame_k[:, None], bounds)[:, 0],
        bands=_range_means(band_frames, bounds),
        centroid=_range_means(fsum[:, None], bounds)[:, 0] / np.maximum(tot_b, 1e-12),
        flatness=_range_means(flat[:, None], bounds)[:, 0],
        frame_kpow=frame_k,
        frame_times=times,
        frame_lohi=fl,
    )


def db(p: np.ndarray | float) -> np.ndarray:
    return 10 * np.log10(np.maximum(p, 1e-12))


def bar_edges(grid: Grid, duration: float) -> np.ndarray:
    """Bar edges (n_bars + 1) of the bars that fit in the audio (a quarter bar of slack at the end)."""
    e = bar_starts(grid)
    if len(e) < 2:
        return e
    bar = float(np.median(np.diff(e)))
    keep = e <= duration + 0.25 * bar
    return e[keep]


def counts_per_bar(times: np.ndarray, edges: np.ndarray) -> np.ndarray:
    idx = np.searchsorted(edges, np.asarray(times, dtype=float), side="right") - 1
    n = len(edges) - 1
    idx = idx[(idx >= 0) & (idx < n)]
    return np.bincount(idx, minlength=n).astype(float)


def layer_activity(stem_db: np.ndarray, mix_db: np.ndarray, range_db: float, below_mix: float):
    """0..1 activity of one stem per bar: level against the stem's own loud bars (95th percentile),
    times audibility against the mix in that bar and against the loud part of the track."""
    ref = float(np.percentile(stem_db, 95))
    own = np.clip((stem_db - (ref - range_db)) / range_db, 0.0, 1.0)
    audible = np.clip((stem_db - (mix_db - below_mix)) / 10.0, 0.0, 1.0)
    alive = np.clip((stem_db - (float(np.percentile(mix_db, 98)) - 50.0)) / 10.0, 0.0, 1.0)
    return own * audible * alive


# ---------------------------------------------------------------- bar features


@dataclass
class BarFeatures:
    edges: np.ndarray
    present: tuple[str, ...]  # stems that exist in the separation
    mix_db: np.ndarray
    energy: np.ndarray
    stem_db: dict[str, np.ndarray]
    act: dict[str, np.ndarray]
    kick: np.ndarray  # bool
    kick_level: np.ndarray  # 0..1, ~fraction of the bar's kicks that sound
    kick_count: np.ndarray
    kick_db: np.ndarray  # drum stem level 40-130 Hz per bar
    hats: np.ndarray  # counts
    snare: np.ndarray
    perc: np.ndarray
    centroid_other: np.ndarray
    hi_db: dict[str, np.ndarray]  # stem -> high band (>2.2 kHz) level per bar
    flat: dict[str, np.ndarray]
    downbeat_db: np.ndarray  # (n_bars, 2) level of the first 150 ms: low (<200 Hz), high (>3.3 kHz)
    beat_db: np.ndarray  # mix level per beat
    beat_bar: np.ndarray  # bar of each beat
    vocal_lead: bool
    vocal_share: float

    @property
    def n(self) -> int:
        return len(self.edges) - 1


def compute_features(
    mix: Audio, stems: Stems, grid: Grid, hits: DrumHits, cfg: ArrangementConfig
) -> BarFeatures:
    edges = bar_edges(grid, mix.duration)
    n = len(edges) - 1
    if n < 8:
        raise AnalyzerSkipped(
            f"the track is too short to read an arrangement ({n} bars)",
            f"el tema es demasiado corto para leer un arreglo ({n} compases)",
        )

    m = spectral_bars(mix.mono(), mix.sr, edges, cfg.n_fft, cfg.hop, lohi=True)
    mix_db = db(m.kpow)
    # Energy 0..1: loudest bars = 1, at least 12 dB of range so a quiet intro is not zero.
    hi = float(np.percentile(mix_db, 98))
    span = float(np.clip(hi - np.percentile(mix_db, 2), 12.0, 30.0))
    energy = np.clip((mix_db - (hi - span)) / span, 0.0, 1.0)

    present = tuple(s for s in STEMS if stems.get(s) is not None)
    hi_band = BAND_EDGES_HZ[:-1] >= 2200
    stem_db, act, hi_db, flat, cent = {}, {}, {}, {}, {}
    kick_db = np.full(n, -120.0)
    kick_band = (BAND_EDGES_HZ[:-1] >= 40) & (BAND_EDGES_HZ[:-1] < 130)
    for s in STEMS:
        a = stems.get(s)
        if a is None:
            stem_db[s] = np.full(n, -120.0)
            act[s] = np.zeros(n)
            hi_db[s] = np.full(n, -120.0)
            flat[s] = np.zeros(n)
            cent[s] = np.zeros(n)
            continue
        sb = spectral_bars(a.mono(), a.sr, edges, cfg.n_fft, cfg.hop)
        stem_db[s] = db(sb.kpow)
        if s == "drums":
            kick_db = db(sb.bands[:, kick_band].sum(axis=1))
        act[s] = layer_activity(stem_db[s], mix_db, cfg.activity_range_db, cfg.audible_below_mix_db)
        hb_db = db(sb.bands[:, hi_band].sum(axis=1))
        hi_db[s] = np.maximum(hb_db, float(np.percentile(hb_db, 95)) - 40.0)  # silence floor
        flat[s] = sb.flatness
        cent[s] = sb.centroid
    if stems.backend == "passthrough":
        # The input is a drum stem: the mix is the drums.
        act["drums"] = np.clip(
            (mix_db - (hi - cfg.activity_range_db)) / cfg.activity_range_db, 0, 1
        )

    # Kick: detected hits, confirmed by the drum stem's kick band. The level against the loud kick
    # bars approximates the fraction of the bar's kicks that sound (half a bar out = ~0.5); it also
    # rejects the scattered false kicks that bass bleed leaves in breakdowns (finding 20).
    kc = counts_per_bar(hits.get("kick").times, edges)
    with_kick = kc[kc >= 1]
    typical = float(np.median(with_kick)) if len(with_kick) else 4.0
    if "drums" in present and (kc >= 1).any():
        ref = float(np.percentile(kick_db[kc >= 1], 90))
        kick_level = np.clip(10 ** ((kick_db - ref) / 10), 0.0, 1.0) * (kc >= 1)
    else:
        kick_level = np.clip(kc / max(typical, 1.0), 0.0, 1.0)
    kick = (kick_level >= 0.35) & (kc >= max(1.0, 0.3 * typical))

    # Downbeat level (first ~150 ms of each bar) below 200 Hz and above 3.3 kHz, for impacts.
    lh = m.frame_lohi
    assert lh is not None
    fps = mix.sr / cfg.hop
    down = np.full((n, 2), -120.0)
    for b in range(n):
        i0 = max(0, int(np.floor(edges[b] * fps)))
        i1 = min(len(lh), i0 + max(2, int(round(0.15 * fps))))
        if i1 > i0:
            down[b] = db(lh[i0:i1].mean(axis=0))

    # Mix level per beat, for stops.
    beats = grid.beats[(grid.beats >= edges[0]) & (grid.beats <= edges[-1])]
    bb = np.searchsorted(m.frame_times, beats)
    beat_db = db(_range_means(m.frame_kpow[:, None], bb)[:, 0]) if len(bb) > 1 else np.zeros(0)
    beat_bar = np.searchsorted(edges, beats[:-1], side="right") - 1

    # Who leads: vocal share of the non-drum loudness, and how often vocals sound.
    pw = {s: 10 ** (stem_db[s] / 10) for s in STEMS}
    nd = pw["bass"].sum() + pw["vocals"].sum() + pw["other"].sum()
    vocal_share = float(pw["vocals"].sum() / nd) if nd > 0 else 0.0
    vocal_presence = float(np.mean(act["vocals"] >= 0.5))
    vocal_lead = (
        "vocals" in present
        and vocal_share >= cfg.song_vocal_share
        and vocal_presence >= cfg.song_vocal_presence
    )
    # Club music with a vocal hook keeps the club grammar: steady kick and long kickless breakdowns.
    if vocal_lead and np.mean(kick) >= 0.6 and vocal_share < 0.45:
        vocal_lead = False

    return BarFeatures(
        edges=edges,
        present=present,
        mix_db=mix_db,
        energy=energy,
        stem_db=stem_db,
        act=act,
        kick=kick,
        kick_level=kick_level,
        kick_count=kc,
        kick_db=kick_db,
        hats=counts_per_bar(hits.get("hihat").times, edges),
        snare=counts_per_bar(hits.get("snare").times, edges),
        perc=counts_per_bar(hits.get("perc").times, edges),
        centroid_other=cent["other"],
        hi_db=hi_db,
        flat=flat,
        downbeat_db=down,
        beat_db=beat_db,
        beat_bar=beat_bar,
        vocal_lead=bool(vocal_lead),
        vocal_share=vocal_share,
    )


def _norm_density(c: np.ndarray) -> np.ndarray:
    ref = float(np.percentile(c, 90))
    return np.clip(c / ref, 0.0, 1.5) if ref > 0 else np.zeros_like(c)


def feature_matrix(f: BarFeatures) -> np.ndarray:
    """Per-bar vectors for segmentation. Units are comparable (0..1-ish); weights encode what a
    producer hears as a section change: kick in/out and layers first, density and timbre after."""
    oc = np.log2(np.maximum(f.centroid_other, 50.0))
    oc_z = np.clip((oc - np.median(oc)) / 2.0, -1.0, 1.0) * (f.act["other"] > 0.2)
    ho = f.hi_db["other"]
    riser = np.clip((ho - np.median(ho)) / 15.0, 0.0, 1.0)
    cols = [
        (f.kick_level, 1.4),
        (f.act["drums"], 1.0),
        (f.act["bass"], 1.2),
        (f.act["other"], 1.0),
        (f.act["vocals"], 1.0),
        (f.energy, 1.0),
        (_norm_density(f.hats), 0.5),
        (_norm_density(f.snare), 0.5),
        (_norm_density(f.perc), 0.4),
        (oc_z, 0.4),
        (riser, 0.6),
    ]
    return np.stack([c * w for c, w in cols], axis=1)


# ---------------------------------------------------------------- phrases and segmentation


def novelty(x: np.ndarray, w: int = 4) -> np.ndarray:
    """Change at the start of each bar: distance between the mean feature vectors of the w bars
    before and after it. Averaged with the same distance skipping the bar right before, so a fill or
    kick-out bar there does not pull the peak one bar early (and a clean step still peaks on it).
    """
    n = len(x)
    out = np.zeros(n)
    for b in range(1, n):
        after = x[b : min(n, b + w)].mean(axis=0)
        plain = x[max(0, b - w) : b].mean(axis=0)
        d = float(np.sum((plain - after) ** 2))
        if b >= 3:
            skip = x[max(0, b - 1 - w) : b - 1].mean(axis=0)
            d = 0.5 * (d + float(np.sum((skip - after) ** 2)))
        out[b] = d
    return out


def estimate_phrase(nov: np.ndarray) -> tuple[int, int, float]:
    """(phrase length in bars, offset of the phrase grid from bar 0, confidence).

    Only clear novelty peaks vote. P = 16 when the changes on multiples of 16 hold most of the mass
    that falls on multiples of 8, and so on down to 4.
    """
    n = len(nov)
    if n < 8:
        return 4, 0, 0.0
    thr = float(np.percentile(nov, 75))
    peaks = np.zeros(n)
    for b in range(1, n - 1):
        if nov[b] > thr and nov[b] >= nov[b - 1] and nov[b] >= nov[b + 1]:
            peaks[b] = nov[b]
    total = peaks.sum()
    if total <= 0:
        return 8, 0, 0.0

    def mass(p: int, o: int) -> float:
        return float(peaks[o::p].sum() / total)

    best: dict[int, tuple[int, float]] = {}
    for p in (4, 8, 16):
        scores = [mass(p, o) for o in range(p)]
        o = int(np.argmax(scores))
        if scores[0] >= 0.6 * scores[o]:
            o = 0  # prefer the grid of bar 0 unless another offset is clearly better
        best[p] = (o, scores[o])
    p = 4
    if best[8][1] >= 0.7 * best[4][1] and best[8][0] % 4 == best[4][0] % 4:
        p = 8
        if best[16][1] >= 0.75 * best[8][1] and best[16][0] % 8 == best[8][0] % 8 and n >= 48:
            p = 16
    o, frac = best[p]
    conf = clamp01((frac - 1.0 / p) / (1.0 - 1.0 / p))
    return p, o, conf


def segment(
    x: np.ndarray, phrase: int, offset: int, cfg: ArrangementConfig
) -> list[tuple[int, int]]:
    """Optimal partition of bars into sections: SSE around each section mean + penalty per section +
    cost of boundaries off the phrase grid. O(n^2) over bars (a few hundred at most)."""
    n, d = x.shape
    cs = np.concatenate([np.zeros((1, d)), np.cumsum(x, axis=0)])
    cs2 = np.concatenate([np.zeros(1), np.cumsum(np.sum(x * x, axis=1))])
    half, four, other = cfg.off_phrase_cost

    def sse(i: int, j: int) -> float:
        s = cs[j] - cs[i]
        return float(cs2[j] - cs2[i] - np.dot(s, s) / (j - i))

    def snap(b: int) -> float:
        r = (b - offset) % phrase
        if r == 0:
            return 0.0
        if phrase >= 8 and r % (phrase // 2) == 0:
            return half
        if r % 4 == 0:
            return four
        return other

    lmin = cfg.min_section_bars
    best = np.full(n + 1, np.inf)
    prev = np.zeros(n + 1, dtype=int)
    best[0] = 0.0
    for j in range(lmin, n + 1):
        cost_j = 0.0 if j == n else snap(j)
        for i in range(0, j - lmin + 1):
            if not np.isfinite(best[i]):
                continue
            if i != 0 and j == n and n - i < lmin:
                continue
            c = best[i] + sse(i, j) + cfg.section_penalty + cost_j
            if c < best[j]:
                best[j], prev[j] = c, i
    if not np.isfinite(best[n]):
        return [(0, n)]
    out = []
    j = n
    while j > 0:
        i = int(prev[j])
        out.append((i, j))
        j = i
    return out[::-1]


# ---------------------------------------------------------------- labels


@dataclass
class SecStats:
    start: int
    end: int
    energy: float
    kick: float
    act: dict[str, float]
    intensity: float
    rising: float  # 0..1 evidence of a build (energy / brightness / snare density rising)
    strength: float  # 0..1 how different it is from its neighbours

    @property
    def length(self) -> int:
        return self.end - self.start


def _slope(y: np.ndarray) -> float:
    if len(y) < 2:
        return 0.0
    t = np.arange(len(y)) - (len(y) - 1) / 2
    return float(np.dot(t, y - y.mean()) / np.dot(t, t))


def section_stats(f: BarFeatures, x: np.ndarray, segs: list[tuple[int, int]]) -> list[SecStats]:
    out = []
    means = [x[a:b].mean(axis=0) for a, b in segs]
    sn = _norm_density(f.snare + f.perc)
    oc = np.log2(np.maximum(f.centroid_other, 50.0))
    # A bassline or vocal chop with one-bar gaps is still a layer of the section.
    pooled = {s: maximum_filter1d(f.act[s], 2) for s in STEMS}
    for k, (a, b) in enumerate(segs):
        act = {s: float(pooled[s][a:b].mean()) for s in STEMS}
        e = float(f.energy[a:b].mean())
        kick = float(f.kick[a:b].mean())
        melodic = max(act["other"], act["vocals"])
        intensity = 0.4 * e + 0.2 * kick + 0.2 * act["bass"] + 0.2 * melodic
        # Build evidence over the section (and its second half, where builds usually happen).
        h = a + (b - a) // 2
        rise = max(
            _slope(f.energy[a:b]) * (b - a) / 0.25,
            _slope(sn[h:b]) * (b - h) / 0.6,
            _slope(oc[a:b]) * (b - a) / 1.0 * (act["other"] > 0.2),
            _slope(f.hi_db["other"][a:b]) * (b - a) / 8.0 * (act["other"] > 0.1),
        )
        d = []
        if k > 0:
            d.append(float(np.sum((means[k] - means[k - 1]) ** 2)))
        if k + 1 < len(segs):
            d.append(float(np.sum((means[k] - means[k + 1]) ** 2)))
        strength = clamp01(min(d) / 2.0) if d else 1.0
        out.append(SecStats(a, b, e, kick, act, float(intensity), clamp01(rise), float(strength)))
    return out


def label_club(st: list[SecStats], has_bass: bool) -> list[tuple[str, float]]:
    """intro / build / drop / breakdown / outro, with a confidence per label.

    A drop is a section with kick, bass and near-top energy ("core"). Melodic layers do not decide
    it (minimal tech house drops are drums + bass + a vocal chop) but they decide the outro: the
    trailing kick+bass sections that lost the drop's top layers are the DJ outro.
    """
    n = len(st)
    bass_need = 0.4 if has_bass else -1.0

    def core(s: SecStats) -> float:
        return 0.5 * s.energy + 0.25 * s.kick + 0.25 * (s.act["bass"] if has_bass else s.kick)

    def melodic(s: SecStats) -> float:
        return max(s.act["other"], s.act["vocals"])

    cmax = max(core(s) for s in st)

    def is_drop(s: SecStats, tol: float) -> bool:
        return s.kick >= 0.6 and s.act["bass"] >= bass_need and core(s) >= cmax - tol

    drop = [is_drop(s, 0.1) for s in st]
    if n >= 3:
        drop[0] = False
    if not any(drop):
        labels = ["section"] * n
        if n >= 2:
            labels[0] = "intro" if core(st[0]) < cmax - 0.05 else "section"
            labels[-1] = "outro" if core(st[-1]) < cmax - 0.05 else "section"
        return [(lb, 0.4) for lb in labels]
    # A section between two drops that keeps kick and bass is still the drop (a variation).
    first = drop.index(True)
    last = n - 1 - drop[::-1].index(True)
    for i in range(first, last + 1):
        if not drop[i] and is_drop(st[i], 0.18):
            drop[i] = True
    # Outro: trailing drop-like sections that lost the top layers or energy of the drops.
    if n >= 3:
        full = [k for k in range(n) if drop[k]]
        ref_mel = float(np.median([melodic(st[k]) for k in full]))
        k = n - 1
        while k > first and not drop[k]:
            k -= 1
        while k > first and drop[k]:
            s = st[k]
            stripped = melodic(s) < ref_mel - 0.25 or core(s) < cmax - 0.06
            if not stripped:
                break
            drop[k] = False
            k -= 1

    labels: list[str] = [""] * n
    conf = [0.0] * n
    for i, s in enumerate(st):
        if drop[i]:
            labels[i] = "drop"
            margin = (core(s) - (cmax - 0.18)) / 0.18
            conf[i] = 0.55 + 0.35 * clamp01(margin)

    def build_score(i: int) -> float:
        s = st[i]
        short = 1.0 if s.length <= 8 else 0.0
        return max(s.rising, 0.6 * short)

    i = 0
    while i < n:
        if drop[i]:
            i += 1
            continue
        j = i
        while j < n and not drop[j]:
            j += 1
        run = list(range(i, j))  # a run of non-drop sections [i, j)
        before_drop = j < n
        after_drop = i > 0
        if before_drop:
            last_i = run[-1]
            bs = build_score(last_i)
            if bs >= 0.5 and (len(run) > 1 or st[last_i].length <= 16 or not after_drop):
                labels[last_i] = "build"
                conf[last_i] = 0.5 + 0.4 * bs
                run = run[:-1]
        for k in run:
            s = st[k]
            if not after_drop:
                labels[k] = "intro"
                conf[k] = 0.75 if k == 0 else 0.6
            elif not before_drop:
                # After the last drop: a kickless section followed by more music is a breakdown.
                if s.kick < 0.3 and k < n - 1:
                    labels[k] = "breakdown"
                    conf[k] = 0.6
                else:
                    labels[k] = "outro"
                    conf[k] = 0.75 if k == n - 1 else 0.6
            else:
                labels[k] = "breakdown"
                dip = clamp01((cmax - core(s)) / 0.3)
                conf[k] = 0.5 + 0.35 * max(dip, 1.0 - s.kick)
        i = j
    return list(zip(labels, conf, strict=True))


def label_song(st: list[SecStats], x: np.ndarray) -> list[tuple[str, float]]:
    """verse / prechorus / chorus / bridge / intro / outro: energy, repetition and vocal activity."""
    n = len(st)
    if n == 1:
        return [("section", 0.4)]
    means = np.array([x[s.start : s.end].mean(axis=0) for s in st])
    norms = np.linalg.norm(means, axis=1) + 1e-9
    sim = (means @ means.T) / np.outer(norms, norms)
    inten = np.array([s.intensity for s in st])
    voc = np.array([s.act["vocals"] for s in st])
    hi = float(np.percentile(inten, 60))
    labels = ["section"] * n
    conf = [0.45] * n
    for i in range(n):
        repeated = any(sim[i, j] >= 0.9 for j in range(n) if j != i)
        if inten[i] >= hi and voc[i] >= 0.3:
            labels[i] = "chorus"
            conf[i] = 0.55 + (0.2 if repeated else 0.0)
        elif voc[i] >= 0.3:
            labels[i] = "verse"
            conf[i] = 0.5 + (0.15 if repeated else 0.0)
    for i in range(n - 1):
        if labels[i] == "verse" and labels[i + 1] == "chorus" and st[i].length <= 8:
            labels[i] = "prechorus"
            conf[i] = 0.5
    choruses = [i for i, lb in enumerate(labels) if lb == "chorus"]
    if len(choruses) >= 2:
        for i in range(choruses[1] + 1, n - 1):
            if labels[i] != "chorus" and max(sim[i, j] for j in range(n) if j != i) < 0.85:
                labels[i] = "bridge"
                conf[i] = 0.5
                break
    if voc[0] < 0.3 and labels[0] in ("section", "verse"):
        labels[0], conf[0] = "intro", 0.7
    if voc[-1] < 0.3 and labels[-1] in ("section", "verse"):
        labels[-1], conf[-1] = "outro", 0.7
    return list(zip(labels, conf, strict=True))


def name_sections(labels: list[str]) -> list[str]:
    """Names in the current language. Repeated labels are numbered by occurrence; consecutive sections with
    the same label are parts of one ("Drop 1", "Drop 1 (part 2)")."""
    runs: list[tuple[str, int]] = []  # (label, part) per section
    for i, lb in enumerate(labels):
        if i > 0 and labels[i - 1] == lb:
            runs.append((lb, runs[-1][1] + 1))
        else:
            runs.append((lb, 1))
    total = {lb: sum(1 for (r, p) in runs if r == lb and p == 1) for lb in set(labels)}
    seen: dict[str, int] = {}
    names = []
    for lb, part in runs:
        if part == 1:
            seen[lb] = seen.get(lb, 0) + 1
        base = label_name(lb)
        if total[lb] > 1 and lb not in UNNUMBERED:
            base = f"{base} {seen[lb]}"
        names.append(base if part == 1 else base + part_marker(part))
    return names


def merge_parts(
    sections: list[Section], transitions: list[Transition]
) -> tuple[list[Section], list[Transition]]:
    """One section per musical part: consecutive sections with the same label become one, and their
    inner boundaries become `variations`. A producer calls the whole thing "Drop 2"; reviewing two
    halves of it by ear is noise (QA stage)."""
    merged: list[Section] = []
    for sec in sections:
        prev = merged[-1] if merged else None
        if prev is not None and prev.label == sec.label:
            n_prev, n_cur = prev.end_bar - prev.start_bar, sec.end_bar - sec.start_bar
            prev.energy = round((prev.energy * n_prev + sec.energy * n_cur) / (n_prev + n_cur), 3)
            prev.confidence = round(min(prev.confidence, sec.confidence), 3)
            prev.variations = [*prev.variations, sec.start_bar]
            prev.end_bar, prev.end_s = sec.end_bar, sec.end_s
        else:
            merged.append(sec.model_copy(update={"index": len(merged)}))
    for t in transitions:
        # "Into Drop 2 (part 2)" → "Variation within Drop 2"
        for part in range(2, 7):
            marker = part_marker(part)
            if marker in t.description:
                for sec in merged:
                    if sec.name in t.description:
                        t.description = t.description.replace(sec.name + marker, sec.name)
                if t.kind == "drop":
                    t.description = t.description.replace(
                        _drop_into(), i18n.t("Variation within ", "Variación dentro de "), 1
                    )
    return merged, transitions


def form_string(labels: list[str]) -> str:
    words = []
    for lb in labels:
        w = form_word(lb)
        if not words or words[-1] != w:
            words.append(w)
    return " · ".join(words)


# ---------------------------------------------------------------- transitions


def _drop_into() -> str:
    """How a drop's transition starts: merge_parts turns it into a variation when the drop is a second part."""
    return i18n.pick("Into ", "Entra ")


def _monotonic_run(y: np.ndarray, end: int, max_len: int, sign: float) -> int:
    """Length (bars) of the longest run ending at bar `end` (exclusive) where `y` moves in `sign`
    direction every bar (a 0.3-unit dip is tolerated once)."""
    k = 0
    dips = 0
    for b in range(end - 1, max(0, end - max_len) - 1, -1):
        if b - 1 < 0:
            break
        step = sign * (y[b] - y[b - 1])
        if step > 0:
            k += 1
        elif step > -0.3 and dips == 0:
            dips += 1
            k += 1
        else:
            break
    return k + 1 if k else 0


def _fmt_time(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 60)}:{int(t % 60):02d}"


def detect_transitions(
    f: BarFeatures, st: list[SecStats], labels: list[str], names: list[str], q: float
) -> list[Transition]:
    edges = f.edges
    n = f.n
    out: list[Transition] = []

    def add(bar: int, kind: str, desc: str, conf: float) -> None:
        bar = int(min(max(bar, 0), n - 1))
        out.append(
            Transition(
                bar=bar,
                time_s=round(max(0.0, float(edges[bar])), 3),
                kind=kind,  # type: ignore[arg-type]
                description=desc,
                confidence=round(clamp01(conf * q), 3),
            )
        )

    bounds = [s.start for s in st[1:]]
    sec_of = {s.start: k for k, s in enumerate(st)}

    # Kick out: 1-4 bars where the kick is gone (or half gone) after a run with kick, the kick back
    # right after, ending on a 4-bar phrase or a section boundary.
    kl = f.kick_level
    b = 1
    while b < n:
        if kl[b] <= 0.6 and kl[b - 1] >= 0.8:
            j = b
            while j < n and kl[j] <= 0.6:
                j += 1
            run = j - b
            before = float(np.mean(kl[max(0, b - 4) : b] >= 0.8))
            target = sec_of.get(j)
            if run <= 4 and j < n and kl[j] >= 0.8 and before >= 0.75 and (target or j % 4 == 0):
                where = (
                    i18n.t("before {name}", "antes de {name}", name=names[target])
                    if target
                    else i18n.t("before bar {n}", "antes del compás {n}", n=j + 1)
                )
                full = float(np.max(kl[b:j])) < 0.35
                bars = (
                    i18n.t("{n} bar", "{n} compás", n=run)
                    if run == 1
                    else i18n.t("{n} bars", "{n} compases", n=run)
                )
                what = (
                    i18n.t("Kick out for {bars}", "El kick sale {bars}", bars=bars)
                    if full
                    else i18n.t(
                        "Kick thinned out (half out) for {bars}",
                        "El kick se recorta (sale a medias) {bars}",
                        bars=bars,
                    )
                )
                depth = clamp01((0.8 - float(np.mean(kl[b:j]))) / 0.6)
                add(b, "kick_out", f"{what} {where}", (0.6 if target else 0.5) + 0.3 * depth)
            b = j
        b += 1

    sn = f.snare + f.perc
    oc = np.log2(np.maximum(f.centroid_other, 50.0))
    # Snare roll building up inside a build.
    sn_n = _norm_density(sn)
    rolled: set[int] = set()
    for k, s in enumerate(st):
        if labels[k] == "build" and s.length >= 2:
            h = s.start + s.length // 2
            if _slope(sn_n[s.start : s.end]) > 0.03 and sn[h : s.end].mean() > 1.5 * max(
                sn[s.start : h].mean(), 1.0
            ):
                rolled.add(k)
                add(
                    s.start,
                    "drum_fill",
                    i18n.t(
                        "Snare roll speeding up through {name}",
                        "Redoble de caja que acelera durante {name}",
                        name=names[k],
                    ),
                    0.7,
                )

    for k, bnd in enumerate(bounds, start=1):
        nxt = names[k]
        # Drum fill: snare/percussion spike in the last bar.
        ctx = sn[max(0, bnd - 9) : bnd - 1]
        base = float(np.median(ctx)) if len(ctx) else 0.0
        last = sn[bnd - 1]
        if last >= max(4.0, 1.8 * base + 2.0) and (k - 1) not in rolled:
            c = clamp01(0.5 + 0.1 * (last - (1.8 * base + 2.0)))
            add(
                bnd - 1,
                "drum_fill",
                i18n.t(
                    "Snare/percussion fill before {name}",
                    "Fill de caja/percusión antes de {name}",
                    name=nxt,
                ),
                c,
            )
        # Riser: high band of "other" (or drums: Demucs often puts noise sweeps there) climbing.
        best = (0, 0.0, "")
        for s in ("other", "drums"):
            if s not in f.present:
                continue
            y = f.hi_db[s]
            r = min(_monotonic_run(y, bnd, 8, +1.0), bnd - st[k - 1].start)
            if r >= 2 and f.act[s][bnd - 1] >= 0.2:
                rise = float(y[bnd - 1] - y[bnd - r])
                noisy = float(np.mean(f.flat[s][bnd - r : bnd]))
                if rise >= 6.0 and noisy >= 0.15 and rise > best[1]:
                    best = (r, rise, s)
        if best[0]:
            r, rise, s = best
            add(
                bnd - r,
                "riser",
                i18n.t(
                    "Noise riser over {r} bars into {name} (+{rise:.0f} dB)",
                    "Riser de ruido durante {r} compases hasta {name} (+{rise:.0f} dB)",
                    r=r,
                    name=nxt,
                    rise=rise,
                ),
                0.5 + 0.4 * clamp01((rise - 6.0) / 12.0),
            )
        # Filter sweep: brightness of "other" moving one way over >= 2 bars.
        if "other" in f.present:
            for sign, word in (
                (+1.0, i18n.pick("opens", "abre")),
                (-1.0, i18n.pick("closes", "cierra")),
            ):
                r = _monotonic_run(oc * 3.0, bnd, 8, sign)  # x3: steps in third-octaves
                r = min(r, bnd - st[k - 1].start)
                if r >= 2 and f.act["other"][bnd - r : bnd].min() >= 0.15:
                    octs = float(sign * (oc[bnd - 1] - oc[bnd - r]))
                    if octs >= 0.6 and not (best[0] and sign > 0):
                        add(
                            bnd - r,
                            "filter_sweep",
                            i18n.t(
                                "Filter {word} over {r} bars before {name} ({octs:.1f} oct)",
                                "El filtro se {word} durante {r} compases antes de {name} "
                                "({octs:.1f} oct)",
                                word=word,
                                r=r,
                                name=nxt,
                                octs=octs,
                            ),
                            0.5 + 0.4 * clamp01((octs - 0.6) / 1.4),
                        )
                        break
        # Stop: a near-silent beat in the last two bars.
        if len(f.beat_db):
            sel = (f.beat_bar >= bnd - 2) & (f.beat_bar < bnd)
            ref_sel = (f.beat_bar >= max(0, bnd - 10)) & (f.beat_bar < bnd - 2)
            if sel.any() and ref_sel.any():
                ref = float(np.median(f.beat_db[ref_sel]))
                gap = f.beat_db[sel]
                if gap.min() < ref - 20.0:
                    gbar = int(f.beat_bar[sel][int(np.argmin(gap))])
                    add(
                        gbar,
                        "stop",
                        i18n.t(
                            "Stop (silence) right before {name}",
                            "Corte (silencio) justo antes de {name}",
                            name=nxt,
                        ),
                        0.8,
                    )
        # Impact: the first downbeat of the new section is much brighter than its next downbeats
        # (crash, boom, reverse-cymbal landing) and not weaker in the lows.
        later = f.downbeat_db[bnd + 1 : min(n, bnd + 8)]
        if len(later) >= 2:
            d_hi = float(f.downbeat_db[bnd, 1] - np.median(later[:, 1]))
            d_lo = float(f.downbeat_db[bnd, 0] - np.median(later[:, 0]))
            loud = f.downbeat_db[bnd, 1] >= float(np.median(f.downbeat_db[:, 1])) - 3.0
            if d_hi >= 4.0 and d_lo >= -1.5 and loud:
                add(
                    bnd,
                    "impact",
                    i18n.t(
                        "Impact (crash/boom) on the first beat of {name}",
                        "Impacto (crash/boom) en el primer tiempo de {name}",
                        name=nxt,
                    ),
                    0.5 + 0.4 * clamp01((d_hi - 4.0) / 8.0),
                )

    # Drop: the moment a drop section starts after something else.
    for k, s in enumerate(st):
        if labels[k] == "drop" and k > 0 and labels[k - 1] != "drop":
            back = [
                stem_name(x)
                for x in STEMS
                if f.act[x][s.start : s.end].mean() >= 0.5
                and f.act[x][st[k - 1].start : st[k - 1].end].mean() < 0.3
            ]
            if f.kick[s.start : s.end].mean() >= 0.6 and st[k - 1].kick < 0.5:
                back.insert(0, "kick")
            joined = ", ".join(back)
            extra = i18n.t(": {s} come in", ": entran {s}", s=joined) if back else ""
            add(s.start, "drop", f"{_drop_into()}{names[k]}{extra}", 0.6 + 0.3 * s.strength)

    out.sort(key=lambda t: (t.bar, t.kind))
    dedup: list[Transition] = []
    for t in out:
        if dedup and dedup[-1].bar == t.bar and dedup[-1].kind == t.kind:
            continue
        dedup.append(t)
    return dedup


# ---------------------------------------------------------------- assembly


def analyze_arrangement(
    mix: Audio,
    stems: Stems,
    grid: Grid,
    hits: DrumHits,
    cfg: ArrangementConfig | None = None,
) -> ArrangementReport:
    cfg = cfg or ArrangementConfig()
    f = compute_features(mix, stems, grid, hits, cfg)
    x = feature_matrix(f)
    nov = novelty(x)
    phrase, offset, _ = estimate_phrase(nov)
    segs = segment(x, phrase, offset, cfg)
    st = section_stats(f, x, segs)
    labeled = label_song(st, x) if f.vocal_lead else label_club(st, "bass" in f.present)
    labels = [lb for lb, _ in labeled]
    names = name_sections(labels)
    # Demucs (quality 0.85) is the reference; with only a drum stem the layers are half the story.
    q = clamp01(stems.quality / 0.85) * (0.6 + 0.4 * grid.tempo_confidence)
    if stems.is_drum_only_input:
        q *= 0.6

    bars = [
        BarInfo(
            index=b,
            start_s=round(max(0.0, float(f.edges[b])), 3),
            end_s=round(float(f.edges[b + 1]), 3),
            energy=round(float(f.energy[b]), 3),
            layers=Layers(**{s: round(float(f.act[s][b]), 3) for s in STEMS}),
            kick=bool(f.kick[b]),
        )
        for b in range(f.n)
    ]
    sections = []
    for k, (s, (lb, c)) in enumerate(zip(st, labeled, strict=True)):
        cur = {x_: s.act[x_] for x_ in STEMS}
        if k == 0:
            lin = [x_ for x_ in STEMS if cur[x_] >= 0.5]
            lout: list[str] = []
        else:
            prev = st[k - 1].act
            lin = [x_ for x_ in STEMS if cur[x_] >= 0.5 and prev[x_] < 0.3]
            lout = [x_ for x_ in STEMS if cur[x_] < 0.3 and prev[x_] >= 0.5]
        sections.append(
            Section(
                index=k,
                label=lb,  # type: ignore[arg-type]
                name=names[k],
                start_bar=s.start,
                end_bar=s.end,
                start_s=round(max(0.0, float(f.edges[s.start])), 3),
                end_s=round(float(f.edges[s.end]), 3),
                energy=round(s.energy, 3),
                confidence=round(clamp01(q * c * (0.75 + 0.25 * s.strength)), 3),
                layers_in=lin,
                layers_out=lout,
            )
        )
    transitions = detect_transitions(f, st, labels, names, q)
    sections, transitions = merge_parts(sections, transitions)
    return ArrangementReport(
        bars=bars,
        sections=sections,
        transitions=transitions,
        phrase_bars=phrase,
        form=form_string(labels),
        energy_curve=[b.energy for b in bars],
    )


@register
class ArrangementMap(Analyzer):
    name = "arrangement"
    version = "0.3.0"
    requires = ("separation", "grid", "voices")
    config_model = ArrangementConfig
    localized = True  # section names, form, transition descriptions

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> ArrangementReport:
        return analyze_arrangement(
            ctx.audio,
            inputs["separation"],
            inputs["grid"],
            inputs["voices"],
            self.config,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------- markdown


def _hedge(c: float) -> str | None:
    if c >= 0.8:
        return ""
    if c >= 0.5:
        return i18n.pick("probably ", "probablemente ")
    return None


def render_markdown_arrangement(r: ArrangementReport) -> list[str]:
    lines = [i18n.pick("## Arrangement", "## Arreglo"), ""]
    conf = float(np.mean([s.confidence for s in r.sections])) if r.sections else 0.0
    h = _hedge(conf)
    if h is not None:
        lines.append(
            i18n.t("Likely form: **{form}**.", "Forma probable: **{form}**.", form=r.form)
            if h
            else i18n.t("Form: **{form}**.", "Forma: **{form}**.", form=r.form)
        )
    else:
        lines.append(
            i18n.t(
                "Tentative form (low confidence): {form}.",
                "Forma tentativa (baja confianza): {form}.",
                form=r.form,
            )
        )
    lines.append(
        i18n.t("Typical phrase: {n} bars.", "Frase típica: {n} compases.", n=r.phrase_bars)
    )
    lines.append("")
    lines.append(
        i18n.pick(
            "| Section | Bars | Time | Energy | In | Out | Confidence |",
            "| Sección | Compases | Tiempo | Energía | Entra | Sale | Confianza |",
        )
    )
    lines.append("|---|---|---|---|---|---|---|")
    for s in r.sections:
        lin = ", ".join(stem_name(x) for x in s.layers_in) or "—"
        lout = ", ".join(stem_name(x) for x in s.layers_out) or "—"
        lines.append(
            f"| {s.name} | {s.start_bar + 1}–{s.end_bar} ({s.end_bar - s.start_bar}) "
            f"| {_fmt_time(s.start_s)}–{_fmt_time(s.end_s)} | {s.energy:.2f} | {lin} | {lout} "
            f"| {s.confidence:.2f} |"
        )
    shown = [t for t in r.transitions if t.confidence >= 0.5]
    if shown:
        lines += ["", i18n.pick("Transitions:", "Transiciones:"), ""]
        for t in shown:
            pre = "" if t.confidence >= 0.8 else i18n.pick("probably: ", "probablemente: ")
            bar = i18n.t("bar {n}", "compás {n}", n=t.bar + 1)
            lines.append(f"- {_fmt_time(t.time_s)} ({bar}) · {pre}{t.description}")
    lines.append("")
    return lines
