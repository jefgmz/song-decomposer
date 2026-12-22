"""Drum hit detection in three classes: kick, snare (snare/clap/rim) and hihat (hats/cymbals).

Backends behind one contract (DrumHits):
- "nmf" (default): band onset candidates on the stem, each accepted only if the semi-adaptive NMF
  activation of that instrument rises at that instant (who owns the energy). Timing stays on the
  original signal for sub-millisecond precision.
- "bands": band onsets on the raw stem + cross-talk suppression. Faster, fails when kick and snare
  spectra overlap (they usually do). Kept as a baseline for the eval harness.
ADTOF (neural) will plug in behind the same contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from decomposer.analyzers.separation import Stems
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    Text,
    register,
)
from decomposer.dsp.lowend import low_end_shape
from decomposer.dsp.nmf import decompose_drums
from decomposer.dsp.onsets import (
    BandOnsets,
    OnsetParams,
    added_level_at,
    bandpass,
    detect_onsets,
    envelope,
    frame_levels_db,
)

INSTRUMENTS: tuple[str, ...] = ("kick", "snare", "hihat")

DEFAULT_PARAMS: dict[str, OnsetParams] = {
    # Keep detection filters at 4th order: steeper zero-phase filters pre-ring for tens of ms and
    # create false onsets before every real hit.
    "kick": OnsetParams(
        detect_band=(30.0, 130.0),
        refine_band=(30.0, 600.0),
        detect_smooth_ms=4.0,
        refine_smooth_ms=1.0,
        # Layered kicks: the click/top starts up to ~30 ms before the sub (finding 16). Capped at
        # 5 kHz so hats, the usual neighbour right before a kick, stay out of the attack band.
        attack_band=(1000.0, 5000.0),
    ),
    "snare": OnsetParams(
        # Refinement band 1-5 kHz: below 1 kHz the kick (simultaneous with claps in
        # four-on-the-floor) and above 5 kHz the hats (often 10-20 ms ahead of a laid-back snare)
        # would capture the attack time.
        detect_band=(200.0, 3000.0),
        refine_band=(1000.0, 5000.0),
        detect_smooth_ms=3.0,
        refine_smooth_ms=0.7,
    ),
    "hihat": OnsetParams(
        detect_band=(7000.0, 15000.0),
        refine_band=(5000.0, 18000.0),
        detect_smooth_ms=2.0,
        refine_smooth_ms=0.5,
    ),
}


@dataclass
class HitTrack:
    times: np.ndarray
    level_db: np.ndarray
    velocity: np.ndarray  # 0..1, relative within the instrument

    def __len__(self) -> int:
        return len(self.times)

    @classmethod
    def empty(cls) -> HitTrack:
        return cls(np.array([]), np.array([]), np.array([]))


@dataclass
class DrumHits:
    tracks: dict[str, HitTrack]
    method: str
    quality: float  # 0..1 prior on detection reliability
    # For people, in both languages (read with str()): the whole graph runs on the hits, so their cache
    # must not depend on the language.
    notes: list[Text] = field(default_factory=list)
    voice_split: Any = None  # analyzers.voices.VoiceSplit once DrumVoices has run

    def get(self, inst: str) -> HitTrack:
        return self.tracks.get(inst, HitTrack.empty())

    def union(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """All hits sorted by time: (times, velocities, instrument index into INSTRUMENTS)."""
        ts, vs, ix = [], [], []
        for i, inst in enumerate(INSTRUMENTS):
            tr = self.get(inst)
            ts.append(tr.times)
            vs.append(tr.velocity)
            ix.append(np.full(len(tr), i))
        t, v, k = np.concatenate(ts), np.concatenate(vs), np.concatenate(ix)
        order = np.argsort(t)
        return t[order], v[order], k[order]


def velocity_from_levels(level_db: np.ndarray, range_db: float = 40.0) -> np.ndarray:
    if len(level_db) == 0:
        return level_db
    ref = np.percentile(level_db, 95)
    return np.clip(1.0 + (level_db - ref) / range_db, 0.02, 1.0)


def _otsu_split(r: np.ndarray) -> tuple[float, float, float] | None:
    """Best two-class split of 1-D values: (threshold, mean_low, mean_high), or None."""
    xs = np.sort(r)
    n = len(xs)
    best, best_i = -1.0, -1
    for i in range(int(0.15 * n), int(0.85 * n)):
        lo, hi = xs[:i], xs[i:]
        between = len(lo) * len(hi) * (lo.mean() - hi.mean()) ** 2
        if between > best:
            best, best_i = between, i
    if best_i < 0:
        return None
    return float(xs[best_i]), float(xs[:best_i].mean()), float(xs[best_i:].mean())


# Physically plausible leakage ceilings (dB of B-band level relative to A's own band) for the case
# where the data cannot tell leakage from a real co-occurring hit (every A hit has a B candidate).
LEAK_PRIOR_DB: dict[tuple[str, str], float] = {
    ("kick", "snare"): -18.0,
    ("snare", "kick"): -12.0,
    ("kick", "hihat"): -30.0,
    ("hihat", "snare"): -25.0,
    ("snare", "hihat"): -20.0,
    ("hihat", "kick"): -40.0,
}


def _nearest_within(ref: np.ndarray, t: np.ndarray, window: float) -> np.ndarray:
    """Index of the nearest ref time within window for each t, or -1."""
    if len(ref) == 0:
        return np.full(len(t), -1)
    idx = (
        np.clip(np.searchsorted(ref, t), 1, len(ref) - 1) if len(ref) > 1 else np.zeros(len(t), int)
    )
    if len(ref) > 1:
        prev = idx - 1
        idx = np.where(np.abs(ref[prev] - t) <= np.abs(ref[idx] - t), prev, idx)
    return np.where(np.abs(ref[idx] - t) <= window, idx, -1)


def suppress_leakage(
    bands: dict[str, BandOnsets],
    coincidence_s: float,
    margin_db: float,
) -> tuple[dict[str, BandOnsets], list[Text]]:
    """Drop B-band onsets that are just A's energy leaking into B's band.

    The leak level L(A→B) is the energy *added* to B's band at A onsets, relative to A's level. It is estimated, in
    order of preference, from:
    1. A onsets with no B candidate nearby (pure leakage samples),
    2. the low mode of a clearly bimodal distribution,
    3. a physical prior per pair, only when the whole distribution sits below that prior.
    A B candidate coincident with an A onset survives if it is margin_db louder than L.
    """
    notes: list[Text] = []
    drop = {k: np.zeros(len(v.times), dtype=bool) for k, v in bands.items()}
    for a_name, a in bands.items():
        if len(a.times) < 8:
            continue
        for b_name, b in bands.items():
            if a_name == b_name or len(b.times) == 0:
                continue
            r = added_level_at(b.frame_db, b.frame_s, a.times) - a.level_db
            has_b = _nearest_within(b.times, a.times, coincidence_s) >= 0
            iso = r[~has_b]
            if len(iso) >= 5:
                leak = float(np.percentile(iso, 90))
            else:
                split = _otsu_split(r)
                if split is not None and split[2] - split[1] > 8.0:
                    leak = split[1]
                elif np.median(r) < LEAK_PRIOR_DB.get((a_name, b_name), -30.0):
                    leak = float(np.median(r))
                else:
                    continue
            near_a = _nearest_within(a.times, b.times, coincidence_s)
            cand = np.nonzero(near_a >= 0)[0]
            if len(cand) == 0:
                continue
            b_added = added_level_at(b.frame_db, b.frame_s, b.times[cand])
            weak = b_added - a.level_db[near_a[cand]] < leak + margin_db
            drop[b_name][cand[weak]] = True
    out: dict[str, BandOnsets] = {}
    for name, bo in bands.items():
        keep = ~drop[name]
        if (~keep).sum():
            n = int((~keep).sum())
            notes.append(
                Text(
                    f"{name}: {n} onsets dropped as bleed from another band",
                    f"{name}: {n} onsets descartados por fuga de otra banda",
                )
            )
        out[name] = BandOnsets(bo.times[keep], bo.level_db[keep], bo.frame_db, bo.frame_s)
    return out, notes


class DrumOnsetConfig(AnalyzerConfig):
    method: Literal["nmf", "bands"] = "nmf"
    nmf_iters: int = 60
    # Candidate gates relative to the instrument's typical hit (median of the louder half), chosen
    # from labelled candidate features on the synthetic suite (see docs/eval-notes.md):
    # - kick: band level. NMF splits energy when a clap lands on the kick, so activation is
    #   unreliable there, while snare-body leakage sits ~14 dB below real kicks in band level.
    # - snare/hihat: NMF activation separates real hits (≥ -8 dB) from leakage (≤ -12 dB).
    kick_band_gate_db: float = -9.0
    # A kick must also add energy below kick_sub_hz: snare bodies and toms (150-250 Hz) leak into
    # the kick band but add almost nothing down there. Real kicks ~0 dB, leakage ~-12 dB.
    kick_sub_hz: float = 90.0
    kick_sub_gate_db: float = -8.0
    # Bass notes the separator left in the drum stem pass both kick gates. A kick's pitch drops
    # (sweep ≥ 1.3 on real tech house kicks), a bass note holds it (sweep 0.94-1.09) and keeps
    # sounding. A candidate is bass only when its pitch is flat (inside the band) *and* it sustains:
    # a pitch that seems to rise means another drum entered the late window, and no clear pitch
    # means no evidence; both stay kicks (finding 20).
    kick_bass_sweep_band: tuple[float, float] = (0.9, 1.12)
    kick_bass_sustain_db: float = -6.0
    # Two overlapping bass notes beat and re-trigger the detector 30-80 ms into the note. Without a
    # pitch drop of its own, a candidate that close after a bass note is part of it.
    kick_bass_tail_ms: float = 80.0
    activation_gate_db: dict[str, float] = {"snare": -12.0, "hihat": -10.5}
    # Snare-band candidates the NMF gives to another instrument are percussion (congas, rims, stabs)
    # when they are loud in the band and not a kick's leakage (finding 19). DrumVoices then decides
    # the final roles by timbre and rhythm.
    perc_band_gate_db: float = -12.0
    perc_kick_exclusion_ms: float = 15.0
    coincidence_ms: float = 12.0
    leak_margin_db: float = 6.0
    # Per-instrument detector latency (detected minus true onset), calibrated on the synthetic suite
    # (decomposer eval synthetic, 2026-12-16). Subtracted from every detection. Re-calibrate on
    # real-timbre data (E-GMD) before trusting sub-ms kick-vs-snare offsets on acoustic kits.
    timing_bias_ms: dict[str, float] = {"kick": -0.85, "snare": -0.14, "hihat": -0.12}


@register
class DrumOnsets(Analyzer):
    name = "drums"
    version = "0.6.1"
    requires = ("separation",)
    config_model = DrumOnsetConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> DrumHits:
        cfg: DrumOnsetConfig = self.config  # type: ignore[assignment]
        stems: Stems = inputs["separation"]
        drums = stems.get("drums")
        if drums is None:
            raise AnalyzerSkipped(
                "the separation produced no drum stem",
                "la separación no produjo un stem de batería",
            )
        return detect_drums(drums.mono(), drums.sr, cfg, stems.quality)


# NMF activation of snare/hats: a bass left in the drum stem adds hundreds of candidates at ~-100 dB
# of activation, which dragged the louder-half median, and so the gate, down by ~60 dB (finding 20).
# Level gates of the kick keep every candidate: there, "nothing added" (-200 dB) is information.
ACTIVATION_RANGE_DB = 60.0


def _typical(levels: np.ndarray, range_db: float | None = None) -> float:
    """Typical hit level: median of the louder half (robust to many weak false candidates).

    range_db: ignore candidates more than this below the loudest ones (p99) first.
    """
    if range_db is not None:
        levels = levels[levels > np.percentile(levels, 99) - range_db]
    return float(np.median(levels[levels >= np.median(levels)]))


def _near(t: np.ndarray, ref: np.ndarray, window_s: float) -> np.ndarray:
    """True where a time has a reference event within ±window_s."""
    if len(ref) == 0 or len(t) == 0:
        return np.zeros(len(t), dtype=bool)
    j = np.clip(np.searchsorted(ref, t), 1, len(ref) - 1)
    return np.minimum(np.abs(ref[j] - t), np.abs(ref[j - 1] - t)) < window_s


def _follows(t: np.ndarray, ref: np.ndarray, window_s: float) -> np.ndarray:
    """True where a time comes after a reference event by less than window_s."""
    if len(ref) == 0 or len(t) == 0:
        return np.zeros(len(t), dtype=bool)
    j = np.searchsorted(ref, t, side="left") - 1
    prev = ref[np.clip(j, 0, len(ref) - 1)]
    return (j >= 0) & (t - prev < window_s)


def _activation_levels(act: np.ndarray, frame_s: float, times: np.ndarray) -> np.ndarray:
    """Peak NMF activation (dB re. its max) in the frames around each time."""
    db = 20 * np.log10(act / (act.max() + 1e-12) + 1e-6)
    n = len(db)
    level = np.full(len(times), -120.0)
    for i, t in enumerate(times):
        c = int(round(t / frame_s))
        a, b = max(0, c - 1), min(n, c + 3)
        if b > a:
            level[i] = db[a:b].max()
    return level


def detect_drums(
    x: np.ndarray, sr: int, cfg: DrumOnsetConfig | None = None, stem_quality: float = 1.0
) -> DrumHits:
    cfg = cfg or DrumOnsetConfig()
    notes: list[Text] = []
    tracks: dict[str, HitTrack] = {}
    if cfg.method == "nmf":
        # NMF decides *who* owns the energy; timing is measured on the original stem, because the
        # STFT masks smear attacks backwards (pre-echo) by up to half a window.
        dec = decompose_drums(x, sr, iters=cfg.nmf_iters, reconstruct=False)
        bass_t = np.array([])  # bass notes found in the drum stem by the kick stage
        for inst in INSTRUMENTS:
            bo = detect_onsets(x, sr, DEFAULT_PARAMS[inst])
            if len(bo.times) == 0:
                tracks[inst] = HitTrack.empty()
                continue
            level = _activation_levels(dec.activations[inst], dec.frame_s, bo.times)
            keep_or_perc = np.zeros(len(bo.times), dtype=bool)
            if inst == "kick":
                keep = bo.level_db > _typical(bo.level_db) + cfg.kick_band_gate_db
                sub_env = envelope(bandpass(x, sr, 0, cfg.kick_sub_hz), sr, 4.0)
                sub_db, sub_fs = frame_levels_db(sub_env, sr)
                sub = added_level_at(sub_db, sub_fs, bo.times)
                keep &= sub > _typical(sub) + cfg.kick_sub_gate_db
                sweep, sustain = low_end_shape(x, sr, bo.times, bo.times)
                lo, hi = cfg.kick_bass_sweep_band
                flat = (sweep >= lo) & (sweep <= hi)
                bass = keep & flat & (sustain > cfg.kick_bass_sustain_db)
                bass |= (
                    keep
                    & ~(sweep > hi)
                    & _follows(bo.times, bo.times[bass], cfg.kick_bass_tail_ms / 1000)
                )
                if bass.any():
                    keep &= ~bass
                    bass_t = bo.times[bass]
                    keep_or_perc |= bass  # already reported above
                    n = int(bass.sum())
                    notes.append(
                        Text(
                            f"kick: {n} bass notes that bled into the drum stem dropped "
                            "(sustained pitch, without a kick's pitch drop)",
                            f"kick: {n} notas de bajo filtradas al stem de batería "
                            "descartadas (tono sostenido, sin la caída de pitch de un kick)",
                        )
                    )
            else:
                keep = level > _typical(level, ACTIVATION_RANGE_DB) + cfg.activation_gate_db[inst]
            if inst == "snare" and keep.any():
                band = bo.level_db - _typical(bo.level_db[keep])
                # Not percussion: the harmonics of a kick or of a bass note left in the stem.
                low = np.sort(np.concatenate([tracks["kick"].times, bass_t]))
                near_low = _near(bo.times, low, cfg.perc_kick_exclusion_ms / 1000)
                perc = ~keep & ~near_low & (band > cfg.perc_band_gate_db)
                t_p = bo.times[perc] - cfg.timing_bias_ms.get(inst, 0.0) / 1000
                tracks["perc"] = HitTrack(t_p, band[perc], velocity_from_levels(band[perc]))
                keep_or_perc |= keep | perc
            else:
                keep_or_perc |= keep
            if (~keep_or_perc).sum():
                n = int((~keep_or_perc).sum())
                notes.append(
                    Text(
                        f"{inst}: {n} candidates dropped (the energy belongs to another instrument)",
                        f"{inst}: {n} candidatos descartados (la energía es de otro instrumento)",
                    )
                )
            times = bo.times[keep] - cfg.timing_bias_ms.get(inst, 0.0) / 1000
            tracks[inst] = HitTrack(times, level[keep], velocity_from_levels(level[keep]))
        return DrumHits(tracks, "nmf", 0.9 * stem_quality, notes)

    bands = {inst: detect_onsets(x, sr, DEFAULT_PARAMS[inst]) for inst in INSTRUMENTS}
    bands, notes = suppress_leakage(bands, cfg.coincidence_ms / 1000, cfg.leak_margin_db)
    for inst, bo in bands.items():
        times = bo.times - cfg.timing_bias_ms.get(inst, 0.0) / 1000
        tracks[inst] = HitTrack(times, bo.level_db, velocity_from_levels(bo.level_db))
    return DrumHits(tracks, "bands", 0.8 * stem_quality, notes)
