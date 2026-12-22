"""BassLine: monophonic transcription of the bass stem, its harmonic role and the key it implies.

Pipeline (all timing on the original stem, never on a masked or resampled signal):
1. Note starts: bass onsets (same detector as PocketMeter) on the stem at full rate.
2. Pitch: a vectorised YIN on the stem low-passed and downsampled 8x (fs ≈ 5.5 kHz, 30-400 Hz). YIN
   with its absolute threshold takes the *first* dip under the threshold, which avoids the classic
   octave-down error of plain autocorrelation. No HMM (pYIN's Viterbi over ~450 states is the slow
   part and buys nothing here: notes are segmented by onsets, then summarised by a median).
3. Notes: each onset opens a note that lasts until the next onset, the level falls 18 dB under the
   note's peak, or voicing is lost. A stable pitch change inside a note (legato / slide without a new
   attack) splits it. The pitch is the median over the voiced frames, corrected by the track's
   global tuning offset, then rounded.
4. Kick bleed: separators leave kick body in the bass stem. A "note" whose pitch falls like a kick
   (sweep ≥ 1.2, dsp.lowend, finding 20) and that is short is dropped.

Nothing is quantised: the MIDI file carries the grid as its tempo map (exporters.bass_midi).
"""

from __future__ import annotations

from typing import Any, Literal, NamedTuple

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.signal import resample_poly

from decomposer import i18n
from decomposer.analyzers.bars import bar_starts
from decomposer.analyzers.drums import velocity_from_levels
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.pocket import BASS_PARAMS
from decomposer.analyzers.separation import Stems
from decomposer.analyzers.tonal import PITCHES, KeyReport, key_name
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    register,
)
from decomposer.core.measure import Measured, clamp01, confidence_tier, count_confidence
from decomposer.dsp.lowend import low_end_shape
from decomposer.dsp.onsets import bandpass, detect_onsets

Movement = Literal["pedal", "riff", "walking", "melodic"]


class BassNote(NamedTuple):
    start_s: float
    end_s: float
    pitch: int  # MIDI note number
    velocity: int  # 1..127


class BassKey(BaseModel):
    """Key implied by the bass alone (not serialised: the contract only carries `key_support`)."""

    key: str  # "G# minor"
    tonic_share: float  # fraction of the bass time on the tonic pitch class
    mode_source: Literal["bass", "key", "prior"]  # who decided major / minor
    confidence: float


class BasslineReport(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    notes: int
    range: tuple[str, str]
    root_histogram: dict[str, float]
    movement: Measured[str]
    key_support: str | None
    summary: list[str]
    # Not part of the JSON contract (docs/api.md): the MIDI note list, and the bass-only key.
    note_events: list[BassNote] = Field(default_factory=list, exclude=True)
    bass_key: BassKey | None = Field(default=None, exclude=True)
    tuning_cents: float = Field(default=0.0, exclude=True)
    coverage: float = Field(
        default=0.0, exclude=True
    )  # fraction of the bars' time with a bass note


class BasslineConfig(AnalyzerConfig):
    fmin_hz: float = 30.0
    fmax_hz: float = 400.0
    downsample: int = 8
    hop_s: float = 0.005
    yin_threshold: float = 0.15
    yin_fallback_margin: float = (
        0.1  # without a dip under the threshold: the first dip this close to the deepest
    )
    clear_margin: float = (
        0.05  # a note's pitch comes from frames this close to its most periodic one (1 = all)
    )
    octave_check: float = (
        0.45  # a dip under this at half the period means the note is an octave up (1 = off)
    )
    max_aperiodicity: float = 0.35  # frames above this are unvoiced
    end_drop_db: float = 18.0
    min_note_ms: float = 50.0
    min_voiced_fraction: float = 0.4
    reattack_db: float = 6.0  # a same-pitch note played again climbs at least this much
    reattack_gap_s: float = 0.06
    legato_min_ms: float = 60.0  # shortest stable pitch run that splits a note without an attack
    # Fraction of the bars' time with a note: at 0.1 the stem says nothing, from 0.2 it is trusted.
    min_coverage: float = 0.1
    key_support_min_confidence: float = 0.25
    kick_sweep: float = 1.2
    kick_max_ms: float = 220.0
    gate_db: float = -45.0  # frames this far under the stem's p99 level are silence


@register
class BassLine(Analyzer):
    name = "bassline"
    version = "0.3.0"
    requires = ("separation", "grid", "key")
    config_model = BasslineConfig
    localized = True  # summary and notes

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> BasslineReport:
        stems: Stems = inputs["separation"]
        bass = stems.get("bass")
        if bass is None:
            raise AnalyzerSkipped(
                "no bass stem (drums-only input)", "no hay stem de bajo (entrada solo de batería)"
            )
        key: KeyReport | None = inputs.get("key")
        return analyze_bassline(
            bass.mono(),
            bass.sr,
            inputs["grid"],
            key,
            stems.quality,
            self.config,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------- pitch tracking


def yin_track(
    x: np.ndarray, sr: int, cfg: BasslineConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """(f0 Hz or NaN, aperiodicity 0..1, level dB, frame period s) on a downsampled copy of x.

    Frame i covers [i * hop, i * hop + window): its time stamp is the window centre.
    """
    ds = cfg.downsample
    y = resample_poly(bandpass(x, sr, 0, 4 * cfg.fmax_hz), 1, ds).astype(np.float64)
    fs = sr / ds
    tau_min = max(2, int(np.floor(fs / cfg.fmax_hz)))
    tau_max = int(np.ceil(fs / cfg.fmin_hz))
    w = max(tau_max, int(0.04 * fs))  # integration window: at least one period of fmin
    hop = max(1, int(round(cfg.hop_s * fs)))
    n_frames = max(0, (len(y) - w - tau_max) // hop)
    f0 = np.full(n_frames, np.nan)
    aper = np.ones(n_frames)
    level = np.full(n_frames, -200.0)
    if n_frames == 0:
        return f0, aper, level, hop / fs
    nfft = 1 << int(np.ceil(np.log2(2 * w + tau_max)))
    taus = np.arange(tau_max + 1)
    sq = np.concatenate([[0.0], np.cumsum(y**2)])
    block = 4096
    for b0 in range(0, n_frames, block):
        idx = np.arange(b0, min(n_frames, b0 + block))
        starts = idx * hop
        seg = y[starts[:, None] + np.arange(w + tau_max)[None, :]]
        a = seg[:, :w]
        r = np.fft.irfft(
            np.conj(np.fft.rfft(a, nfft, axis=1)) * np.fft.rfft(seg, nfft, axis=1), nfft, axis=1
        )[:, : tau_max + 1]
        e0 = sq[starts + w] - sq[starts]
        et = sq[starts[:, None] + taus[None, :] + w] - sq[starts[:, None] + taus[None, :]]
        d = np.maximum(e0[:, None] + et - 2 * r, 0.0)
        cm = np.cumsum(d[:, 1:], axis=1)
        dn = np.ones_like(d)
        dn[:, 1:] = d[:, 1:] * taus[None, 1:] / np.maximum(cm, 1e-12)
        level[idx] = 10 * np.log10(e0 / w + 1e-12)
        sub = dn[:, tau_min : tau_max + 1]
        below = sub < cfg.yin_threshold
        # No dip under the threshold (a separated stem carries bleed): not the deepest dip, which is often
        # twice the period (an octave down), but the first one nearly as deep (finding 36).
        near_min = sub <= sub.min(axis=1, keepdims=True) + cfg.yin_fallback_margin
        first = np.where(below.any(axis=1), np.argmax(below, axis=1), np.argmax(near_min, axis=1))
        # From the first dip under the threshold, walk down to its local minimum.
        rising = np.concatenate([np.diff(sub, axis=1) >= 0, np.ones((len(sub), 1), bool)], axis=1)
        cols = np.arange(sub.shape[1])[None, :]
        k = np.argmax(rising & (cols >= first[:, None]), axis=1)
        t = k + tau_min
        rows = np.arange(len(sub))
        # Octave check: kick bleed in a separated stem makes twice the period look periodic. If half the
        # period also has a clear dip, the note is that octave (finding 36).
        if cfg.octave_check < 1.0:
            half = np.round(t / 2).astype(int)
            lo = np.clip(half - 1, tau_min, tau_max)
            hi = np.clip(half + 2, tau_min + 1, tau_max + 1)
            dip = np.array(
                [dn[r, a:b].min() if b > a else 1.0 for r, a, b in zip(rows, lo, hi, strict=True)]
            )
            arg = np.array(
                [
                    a + int(np.argmin(dn[r, a:b])) if b > a else 0
                    for r, a, b in zip(rows, lo, hi, strict=True)
                ]
            )
            up = (half >= tau_min) & (dip < cfg.octave_check)
            t = np.where(up, arg, t)
        # Parabolic interpolation of the dip for sub-sample period precision.
        tc = np.clip(t, 1, tau_max - 1)
        y0, y1, y2 = dn[rows, tc - 1], dn[rows, tc], dn[rows, tc + 1]
        den = y0 - 2 * y1 + y2
        safe = np.where(np.abs(den) > 1e-12, den, 1.0)
        shift = np.where(np.abs(den) > 1e-12, np.clip(0.5 * (y0 - y2) / safe, -0.5, 0.5), 0.0)
        aper[idx] = dn[rows, t]
        f0[idx] = fs / (t + shift)
    frame_s = hop / fs
    return f0, aper, level, frame_s


# ---------------------------------------------------------------- notes


def _hz_to_midi(f: np.ndarray) -> np.ndarray:
    return 69.0 + 12.0 * np.log2(np.asarray(f, dtype=float) / 440.0)


def note_name(m: int) -> str:
    return f"{PITCHES[m % 12]}{m // 12 - 1}"


def _runs(values: np.ndarray) -> list[tuple[int, int, int]]:
    """Runs of equal integers: (start, end_exclusive, value)."""
    out = []
    i = 0
    while i < len(values):
        j = i
        while j < len(values) and values[j] == values[i]:
            j += 1
        out.append((i, j, int(values[i])))
        i = j
    return out


def transcribe(
    x: np.ndarray, sr: int, cfg: BasslineConfig | None = None
) -> tuple[list[BassNote], float]:
    """(notes, tuning offset in cents). Monophonic: notes never overlap."""
    cfg = cfg or BasslineConfig()
    onsets = detect_onsets(x, sr, BASS_PARAMS)
    if len(onsets.times) == 0:
        return [], 0.0
    f0, aper, level, frame_s = yin_track(x, sr, cfg)
    if len(f0) == 0:
        return [], 0.0
    win_s = (cfg.downsample * max(int(np.ceil(sr / cfg.downsample / cfg.fmin_hz)), 1)) / sr
    centre = np.arange(len(f0)) * frame_s + 0.5 * max(win_s, 0.04)
    gate = np.percentile(level, 99) + cfg.gate_db
    voiced = (aper < cfg.max_aperiodicity) & (level > gate) & np.isfinite(f0)
    semis = np.where(voiced, _hz_to_midi(np.where(np.isfinite(f0), f0, 1.0)), np.nan)

    # Kick bleed: a pitch that falls like a kick at the start of a short "note".
    sweep, _ = low_end_shape(x, sr, onsets.times, onsets.times)

    raw: list[tuple[float, float, float, float]] = []  # (start, end, median semitone, peak dB)
    times = onsets.times
    for i, t0 in enumerate(times):
        t_next = times[i + 1] if i + 1 < len(times) else t0 + 4.0
        a = int(np.searchsorted(centre, t0 + 0.015))
        b = int(np.searchsorted(centre, t_next - 0.005))
        if b - a < 3:
            continue
        lv = level[a:b]
        peak_i = int(np.argmax(lv[: max(1, int(0.06 / frame_s))]))
        peak = float(lv[peak_i])
        # End: level falls under peak - end_drop_db, or voicing lost for 30 ms.
        end = b
        low = np.flatnonzero(lv[peak_i:] < peak - cfg.end_drop_db)
        if len(low):
            end = min(end, a + peak_i + int(low[0]))
        v = voiced[a:end]
        gap = int(0.03 / frame_s)
        run = 0
        for k, ok in enumerate(v):
            run = 0 if ok else run + 1
            if run >= gap and k > gap:
                end = a + k - gap + 1
                break
        seg = semis[a:end]
        if len(seg) == 0 or np.mean(np.isfinite(seg)) < cfg.min_voiced_fraction:
            continue
        # The pitch is read on the note's clearest frames: in a separated stem a kick over the note makes
        # its frames noisy and an octave low (finding 36).
        if cfg.clear_margin < 1.0:
            ap = aper[a:end]
            seg = np.where(
                ap <= np.nanmin(np.where(np.isfinite(seg), ap, np.nan)) + cfg.clear_margin,
                seg,
                np.nan,
            )
        t_end = min(float(centre[end - 1]) + frame_s, t_next)
        if (
            np.isfinite(sweep[i])
            and sweep[i] >= cfg.kick_sweep
            and (t_end - t0) * 1000 < cfg.kick_max_ms
        ):
            continue
        # Legato splits: stable runs of a different rounded pitch.
        ok = np.isfinite(seg)
        r = np.rint(seg[ok]).astype(int)
        tt = centre[a:end][ok]
        if len(r) >= 5:
            r = _median_filter_int(r, 5)
        min_run = max(1, int(cfg.legato_min_ms / 1000 / frame_s))
        pieces = [p for p in _runs(r) if p[1] - p[0] >= min_run]
        if len(pieces) <= 1:
            raw.append((float(t0), t_end, float(np.nanmedian(seg)), peak))
            continue
        # Merge consecutive pieces of the same pitch separated by short glitches.
        merged: list[list[int]] = []
        for p in pieces:
            if merged and merged[-1][2] == p[2]:
                merged[-1][1] = p[1]
            else:
                merged.append(list(p))
        for j, (s, e, _) in enumerate(merged):
            ps = float(t0) if j == 0 else float(tt[s]) - 0.5 * frame_s
            pe = t_end if j == len(merged) - 1 else float(tt[merged[j + 1][0]]) - 0.5 * frame_s
            vals = seg[ok][s:e]
            raw.append((ps, pe, float(np.median(vals)), peak))

    raw = [n for n in raw if (n[1] - n[0]) * 1000 >= cfg.min_note_ms]
    if not raw:
        return [], 0.0
    st = np.array([n[2] for n in raw])
    dur = np.array([n[1] - n[0] for n in raw])
    # Global tuning: duration-weighted circular mean of the residual to the nearest semitone.
    ang = 2 * np.pi * (st - np.rint(st))
    tune = float(np.angle(np.sum(dur * np.exp(1j * ang))) / (2 * np.pi))
    pitches = np.rint(st - tune).astype(int)
    vel = velocity_from_levels(np.array([n[3] for n in raw]), 30.0)
    notes = [
        BassNote(round(s, 4), round(e, 4), int(p), int(np.clip(round(1 + 126 * v), 1, 127)))
        for (s, e, _, _), p, v in zip(raw, pitches, vel, strict=True)
    ]
    # Same pitch back to back is one note unless it is played again: the level must rise. The onset
    # detector also fires on the ripple of a sustained note, which split every bass note of real lines into
    # pieces of ~80 ms (BabySlakh: 3-4 times too many notes, finding 35).
    rise = _attack_rise(level, centre, frame_s)
    out: list[BassNote] = []
    for n in notes:
        if (
            out
            and out[-1].pitch == n.pitch
            and n.start_s - out[-1].end_s < cfg.reattack_gap_s
            and rise(n.start_s) < cfg.reattack_db
        ):
            out[-1] = out[-1]._replace(end_s=n.end_s)
            continue
        out.append(n)
    return out, round(tune * 100, 1)


def _attack_rise(level: np.ndarray, centre: np.ndarray, frame_s: float):
    """dB the level climbs from just before a time to just after it."""
    span = max(1, int(0.04 / frame_s))

    def rise(t: float) -> float:
        i = int(np.searchsorted(centre, t))
        before, after = level[max(0, i - span) : i + 1], level[i : i + span]
        if not len(before) or not len(after):
            return np.inf
        return float(after.max() - before.min())

    return rise


def _median_filter_int(r: np.ndarray, k: int) -> np.ndarray:
    pad = k // 2
    p = np.concatenate([np.full(pad, r[0]), r, np.full(pad, r[-1])])
    win = np.lib.stride_tricks.sliding_window_view(p, k)
    return np.median(win, axis=1).astype(int)


# ---------------------------------------------------------------- musical description


def pitch_class_histogram(notes: list[BassNote], weights: np.ndarray | None = None) -> np.ndarray:
    h = np.zeros(12)
    for i, n in enumerate(notes):
        w = n.end_s - n.start_s
        if weights is not None:
            w *= weights[i]
        h[n.pitch % 12] += w
    return h / h.sum() if h.sum() > 0 else h


def downbeat_weights(notes: list[BassNote], grid: Grid) -> np.ndarray:
    """1.0 for every note, 2.0 for notes sounding over a bar start: the root lives on the one."""
    starts = bar_starts(grid)
    w = np.ones(len(notes))
    if len(starts) == 0:
        return w
    for i, n in enumerate(notes):
        j = np.searchsorted(starts, n.start_s - 0.06)
        if j < len(starts) and starts[j] < n.end_s:
            w[i] = 2.0
    return w


# Scale degrees (semitones above the tonic) that tell the modes apart, and how much each counts.
MINOR_DEGREES = {3: 1.0, 8: 0.7, 10: 0.5}
MAJOR_DEGREES = {4: 1.0, 9: 0.7, 11: 0.5}
MODE_EVIDENCE = 0.04  # duration share of mode-defining degrees needed to decide the mode


def bass_key(notes: list[BassNote], grid: Grid, key: KeyReport | None = None) -> BassKey | None:
    """Key the bass implies.

    Tonic: the pitch class the bass dwells on (duration, double weight over bar starts): in minimal
    electronic music the bass sits on the root far more than the harmony does.
    Mode: the degrees that define it (minor 3rd / 6th / 7th vs major 3rd / 6th / 7th). Bass lines often
    skip them (root, fifth, octave); then the global key finder's mode is used if it agrees on the
    tonic, and otherwise minor, the prior for club music, with low confidence.
    """
    if len(notes) < 8:
        return None
    h = pitch_class_histogram(notes, downbeat_weights(notes, grid))
    tonic = int(np.argmax(h))
    sorted_h = np.sort(h)[::-1]
    tonic_margin = clamp01((sorted_h[0] - sorted_h[1]) / 0.25)
    plain = pitch_class_histogram(notes)
    ev_min = sum(w * plain[(tonic + d) % 12] for d, w in MINOR_DEGREES.items())
    ev_maj = sum(w * plain[(tonic + d) % 12] for d, w in MAJOR_DEGREES.items())
    diff = ev_min - ev_maj
    if abs(diff) >= MODE_EVIDENCE:
        mode = "minor" if diff > 0 else "major"
        mode_conf = clamp01(0.6 + abs(diff) / 0.2)
        source = "bass"
    else:
        mode, mode_conf, source = "minor", 0.35, "prior"
        if key is not None:
            k_pc, k_mode = _key_parts(key.key.value)
            if k_pc == tonic:
                mode, source = k_mode, "key"
                mode_conf = clamp01(0.4 + 0.5 * key.key.confidence)
    conf = count_confidence(len(notes), 24) * (0.4 + 0.6 * tonic_margin) * mode_conf
    return BassKey(
        key=key_name(tonic, mode),
        tonic_share=round(float(h[tonic]), 3),
        mode_source=source,
        confidence=round(clamp01(conf), 3),
    )


def _bar_patterns(notes: list[BassNote], grid: Grid) -> list[frozenset[tuple[int, int]]]:
    """Per bar: the set of (16th step, pitch) of the notes starting in it."""
    starts = bar_starts(grid)
    n_bars = max(len(starts) - 1, 0)
    bars: list[set[tuple[int, int]]] = [set() for _ in range(n_bars)]
    if n_bars == 0:
        return []
    t = np.array([n.start_s for n in notes])
    beat, phase, _ = grid.locate(t)
    k = np.rint(phase * 4).astype(int)
    beat = beat + (k == 4)
    k %= 4
    rel = beat - grid.downbeat_index % grid.beats_per_bar
    bar = np.floor_divide(rel, grid.beats_per_bar)
    step = (rel % grid.beats_per_bar) * 4 + k
    for b, s, n in zip(bar, step, notes, strict=True):
        if 0 <= b < n_bars:
            bars[b].add((int(s), n.pitch))
    return [frozenset(b) for b in bars]


def repetition_score(notes: list[BassNote], grid: Grid) -> tuple[float, int]:
    """(best mean Jaccard similarity of bar i with bar i+p, p) over periods of 1, 2 and 4 bars."""
    bars = _bar_patterns(notes, grid)
    best, best_p = 0.0, 1
    for p in (1, 2, 4):
        sims = [
            len(bars[i] & bars[i + p]) / len(bars[i] | bars[i + p])
            for i in range(len(bars) - p)
            if bars[i] and bars[i + p]
        ]
        if len(sims) >= 4:
            s = float(np.mean(sims))
            if s > best + 0.02:  # prefer the shorter period on ties
                best, best_p = s, p
    return best, best_p


def classify_movement(
    notes: list[BassNote], grid: Grid
) -> tuple[Movement, float, dict[str, float]]:
    """(movement, raw confidence 0..1, features)."""
    hist = pitch_class_histogram(notes)
    top = float(hist.max())
    rep, period = repetition_score(notes, grid)
    p = np.array([n.pitch for n in notes])
    iv = np.abs(np.diff(p))
    moves = iv[iv > 0]
    step_share = float(np.mean(moves <= 2)) if len(moves) else 0.0
    leap_share = float(np.mean(moves >= 5)) if len(moves) else 0.0
    # Octave jumps are a pedal's ornament, not melody.
    octaves = float(np.mean(moves % 12 == 0)) if len(moves) else 0.0
    feats = {
        "top_share": round(top, 3),
        "repetition": round(rep, 3),
        "period_bars": float(period),
        "step_share": round(step_share, 3),
        "leap_share": round(leap_share, 3),
        "octave_share": round(octaves, 3),
        "distinct_pcs": float(np.sum(hist > 0.03)),
    }
    if top >= 0.7:
        return "pedal", clamp01((top - 0.55) / 0.3), feats
    if rep >= 0.5:
        return "riff", clamp01((rep - 0.35) / 0.4), feats
    if step_share >= 0.6:
        return "walking", clamp01((step_share - 0.45) / 0.35), feats
    return "melodic", clamp01(0.3 + leap_share), feats


# How each Movement value reads, (English, Spanish).
MOVEMENT_NAMES: dict[str, tuple[str, str]] = {
    "pedal": ("pedal (almost always the same note)", "pedal (casi siempre la misma nota)"),
    "riff": ("riff (a short repeating pattern)", "riff (patrón corto que se repite)"),
    "walking": ("walking (moves stepwise)", "walking (se mueve por grados conjuntos)"),
    "melodic": (
        "melodic (wide leaps, little repetition)",
        "melódico (saltos amplios, poca repetición)",
    ),
}


def _key_parts(k: str) -> tuple[int, str]:
    name, mode = k.split()
    return PITCHES.index(name), mode


def relative_of(k: str) -> str:
    pc, mode = _key_parts(k)
    return key_name((pc + 3) % 12, "major") if mode == "minor" else key_name((pc + 9) % 12, "minor")


def analyze_bassline(
    x: np.ndarray,
    sr: int,
    grid: Grid,
    key: KeyReport | None,
    quality: float,
    cfg: BasslineConfig | None = None,
) -> BasslineReport:
    cfg = cfg or BasslineConfig()
    notes, tuning = transcribe(x, sr, cfg)
    if len(notes) < 4:
        raise AnalyzerSkipped(
            f"the bass stem has too few pitched notes ({len(notes)})",
            f"el stem de bajo tiene muy pocas notas con altura ({len(notes)})",
        )
    hist = pitch_class_histogram(notes)
    root_hist = {PITCHES[i]: round(float(hist[i]), 3) for i in np.argsort(-hist) if hist[i] > 0}
    pitches = np.array([n.pitch for n in notes])
    # Range: ignore single stray notes (misdetections) when the line has enough notes.
    vals, counts = np.unique(pitches, return_counts=True)
    keep = vals[counts >= 2] if len(notes) >= 20 and np.any(counts >= 2) else vals
    rng = (note_name(int(keep.min())), note_name(int(keep.max())))

    # How much of the track the stem actually covers: Demucs sometimes leaves most of the bass in
    # the drum stem (finding 20), and a near-empty stem must not speak for the whole line.
    starts = bar_starts(grid)
    span = float(starts[-1] - starts[0]) if len(starts) > 1 else x.shape[-1] / sr
    coverage = clamp01(sum(n.end_s - n.start_s for n in notes) / max(span, 1e-6))
    q = quality * clamp01((coverage - cfg.min_coverage) / cfg.min_coverage)

    movement, mconf, feats = classify_movement(notes, grid)
    m = Measured(
        value=movement,
        confidence=round(clamp01(q * count_confidence(len(notes), 24) * mconf), 3),
        note=i18n.t(
            "most-used note {top:.0%} of the time, bar-to-bar repetition {rep:.2f}, "
            "period of {period} bar(s)",
            "nota más usada {top:.0%} del tiempo, repetición entre compases "
            "{rep:.2f}, período de {period} compás(es)",
            top=feats["top_share"],
            rep=feats["repetition"],
            period=int(feats["period_bars"]),
        ),
    )
    bk = bass_key(notes, grid, key)
    if bk is not None:
        bk = bk.model_copy(update={"confidence": round(clamp01(bk.confidence * q), 3)})
    support = None
    if (
        bk is not None
        and bk.confidence >= cfg.key_support_min_confidence
        and coverage >= 2 * cfg.min_coverage  # a near-empty stem does not overrule the key finder
        and (key is None or bk.key != key.key.value)
    ):
        support = bk.key

    report = BasslineReport(
        notes=len(notes),
        range=rng,
        root_histogram=root_hist,
        movement=m,
        key_support=support,
        summary=[],
        note_events=notes,
        bass_key=bk,
        tuning_cents=tuning,
        coverage=round(coverage, 3),
    )
    report.summary = _summary(report, key)
    return report


CAMELOT_HINT = (
    "in minimal tracks the bass often marks the tonal centre better than the harmony",
    "en temas mínimos el bajo suele marcar el centro tonal mejor que la armonía",
)


def _summary(r: BasslineReport, key: KeyReport | None) -> list[str]:
    out: list[str] = []
    tops = list(r.root_histogram.items())[:3]
    roots = ", ".join(f"{pc} ({share:.0%})" for pc, share in tops)
    out.append(
        i18n.t(
            "{n} notes transcribed between **{lo} and {hi}**; the ones heard most: {roots}.",
            "{n} notas transcritas entre **{lo} y {hi}**; las que más suenan: {roots}.",
            n=r.notes,
            lo=r.range[0],
            hi=r.range[1],
            roots=roots,
        )
    )
    if r.coverage < 0.2:
        out.append(
            i18n.t(
                "The bass stem is almost empty (notes {c:.0%} of the time): the separator probably "
                "left much of the bass in another stem; what follows is unreliable.",
                "El stem de bajo está casi vacío (notas el {c:.0%} del tiempo): el separador "
                "probablemente dejó gran parte del bajo en otro stem; lo que sigue es poco fiable.",
                c=r.coverage,
            )
        )
    mv = i18n.pick(*MOVEMENT_NAMES[r.movement.value])
    if r.movement.tier == "high":
        out.append(i18n.t("Movement: **{mv}**.", "Movimiento: **{mv}**.", mv=mv))
    elif r.movement.tier == "medium":
        out.append(
            i18n.t("Movement: probably **{mv}**.", "Movimiento: probablemente **{mv}**.", mv=mv)
        )
    bk = r.bass_key
    if bk is not None and (confidence_tier(bk.confidence) != "low" or r.key_support):
        tonic = bk.key.split()[0]
        minor = bk.key.endswith("minor")
        mode = i18n.pick("minor", "menor") if minor else i18n.pick("major", "mayor")
        mode_note = {
            "bass": "",
            "key": i18n.t(
                " (the harmony sets the {mode} mode: the bass does not play the third)",
                " (el modo {mode} lo pone la armonía: el bajo no toca la tercera)",
                mode=mode,
            ),
            "prior": i18n.t(
                " (the bass does not play the third: {mode} is the most common choice in club "
                "music, not a measurement)",
                " (el bajo no toca la tercera: el modo {mode} es la opción más común en "
                "música de club, no una medición)",
                mode=mode,
            ),
        }[bk.mode_source]
        if r.key_support and key is not None:
            rel = relative_of(key.key.value) == bk.key
            why = (
                i18n.pick(
                    "it is its relative: same key signature, another centre",
                    "es su relativa: misma armadura, otro centro",
                )
                if rel
                else i18n.pick(*CAMELOT_HINT)
            )
            out.append(
                i18n.t(
                    "The bass revolves around **{tonic}** ({share:.0%} of the time) and suggests "
                    "**{bk}**{mode_note}, not {key} ({why}).",
                    "El bajo gira en torno a **{tonic}** ({share:.0%} del tiempo) y sugiere "
                    "**{bk}**{mode_note}, no {key} ({why}).",
                    tonic=tonic,
                    share=bk.tonic_share,
                    bk=bk.key,
                    mode_note=mode_note,
                    key=key.key.value,
                    why=why,
                )
            )
        elif r.key_support:
            out.append(
                i18n.t(
                    "The bass suggests **{bk}** (centred on {tonic}){mode_note}.",
                    "El bajo sugiere **{bk}** (centro en {tonic}){mode_note}.",
                    bk=bk.key,
                    tonic=tonic,
                    mode_note=mode_note,
                )
            )
        elif key is not None and bk.key == key.key.value:
            out.append(
                i18n.t(
                    "The bass confirms the key **{key}** (centred on {tonic}).",
                    "El bajo confirma la tonalidad **{key}** (centro en {tonic}).",
                    key=key.key.value,
                    tonic=tonic,
                )
            )
    if abs(r.tuning_cents) >= 20:
        out.append(
            i18n.t(
                "Bass tuning off by {c:+.0f} cents from A=440.",
                "Afinación del bajo desplazada {c:+.0f} cents respecto de A=440.",
                c=r.tuning_cents,
            )
        )
    out.append(
        i18n.pick(
            "The line is in `bass.mid`, with its real timing over the track's tempo map.",
            "La línea está en `bass.mid`, con el timing real sobre el tempo map del tema.",
        )
    )
    return out


def _dots(c: float) -> str:
    return "●●●" if c >= 0.8 else "●●○" if c >= 0.5 else "●○○"


def render_markdown_bassline(r: BasslineReport) -> list[str]:
    out = [i18n.pick("## Bassline", "## Línea de bajo"), ""]
    out += [f"- {s}" for s in r.summary]
    out += ["", i18n.pick("| Note | Time |", "| Nota | Tiempo |"), "|---|---|"]
    for pc, share in list(r.root_histogram.items())[:6]:
        if share >= 0.01:
            out.append(f"| {pc} | {share:.0%} |")
    out += [
        "",
        i18n.t(
            "Movement: {mv} {dots} ({note}).",
            "Movimiento: {mv} {dots} ({note}).",
            mv=r.movement.value,
            dots=_dots(r.movement.confidence),
            note=r.movement.note,
        ),
    ]
    if r.bass_key is not None:
        out.append(
            i18n.t(
                "Key the bass suggests: {key} {dots}.",
                "Tonalidad que sugiere el bajo: {key} {dots}.",
                key=r.bass_key.key,
                dots=_dots(r.bass_key.confidence),
            )
        )
    out.append("")
    return out
