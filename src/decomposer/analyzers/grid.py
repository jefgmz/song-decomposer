"""Tempo grid: beats, downbeats, click detection and kick anchoring (ADR-0003)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from pydantic import BaseModel
from scipy.ndimage import gaussian_filter1d

from decomposer.analyzers.beats import BeatEvidence
from decomposer.analyzers.drums import INSTRUMENTS, DrumHits
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    register,
)
from decomposer.core.measure import Measured, clamp01, weighted_median
from decomposer.rhythm import STEPS, best_template_score, hit_accents

ONBEAT_WINDOW = 0.1  # fraction of a beat: excludes swung 16ths from the beat tracker

# A downbeat a few ms into the file (encoder padding, pre-roll) is still bar 1, instead of leaving a
# whole empty bar before it.
BAR_ONE_TOLERANCE_S = 0.06


@dataclass
class Grid:
    beats: np.ndarray  # beat times (s), covering the whole track
    downbeat_index: int  # index of the first bar start in `beats`
    beats_per_bar: int
    bpm: float
    click_locked: bool
    drift_ms: float  # p95-p5 deviation of the tracked grid from constant tempo
    anchor: str  # "kick" | "ensemble"
    tempo_confidence: float
    downbeat_confidence: float
    alternatives_bpm: list[float]
    metre_confidence: float = 0.5

    def locate(self, t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(beat index, phase within the beat in [0,1), beat duration in s) for each time."""
        t = np.asarray(t, dtype=float)
        i = np.clip(np.searchsorted(self.beats, t, side="right") - 1, 0, len(self.beats) - 2)
        dur = self.beats[i + 1] - self.beats[i]
        return i, (t - self.beats[i]) / dur, dur

    def bar_one(self) -> int:
        """Beat index where bar 1 starts: the bar that contains the start of the audio. Negative when
        that downbeat falls before the first tracked beat."""
        bpb = self.beats_per_bar
        b = self.downbeat_index % bpb
        while b + bpb < len(self.beats) and self.beats[b + bpb] <= BAR_ONE_TOLERANCE_S:
            b += bpb
        period = float(self.beats[1] - self.beats[0])
        t = float(self.beats[b])
        while t > BAR_ONE_TOLERANCE_S:
            b -= bpb
            t -= bpb * period
        return b

    def bar_start_index(self, beat_index: np.ndarray) -> np.ndarray:
        return beat_index - (beat_index - self.downbeat_index) % self.beats_per_bar

    def to_report(self) -> TempoReport:
        return TempoReport(
            bpm=Measured(value=round(self.bpm, 2), confidence=self.tempo_confidence, unit="BPM"),
            alternatives_bpm=[round(b, 2) for b in self.alternatives_bpm],
            click_locked=Measured(
                value=self.click_locked,
                confidence=clamp01(self.tempo_confidence * (0.95 if self.click_locked else 0.85)),
            ),
            drift_ms=round(self.drift_ms, 2),
            first_downbeat_s=Measured(
                value=round(float(self.beats[self.downbeat_index]), 4),
                confidence=self.downbeat_confidence,
                unit="s",
            ),
            time_signature=f"{self.beats_per_bar}/4",
            metre=Measured(value=f"{self.beats_per_bar}/4", confidence=self.metre_confidence),
            anchor=self.anchor,
        )


class TempoReport(BaseModel):
    bpm: Measured[float]
    alternatives_bpm: list[float]
    click_locked: Measured[bool]
    drift_ms: float
    first_downbeat_s: Measured[float]
    time_signature: str
    metre: Measured[str] | None = None  # time_signature with its confidence (None: older analyses)
    anchor: str


# ---------------------------------------------------------------- tempo estimation


def estimate_tempo(
    times: np.ndarray,
    weights: np.ndarray,
    duration: float,
    bpm_range: tuple[float, float] = (60.0, 200.0),
    prior_center: float = 120.0,
    prior_octaves: float = 0.7,
) -> tuple[float, float, list[float]]:
    """(bpm, peak salience 0..1, alternative bpms) from hit autocorrelation."""
    res = 0.005
    n = int(duration / res) + 2
    env = np.zeros(n)
    np.add.at(env, np.clip((times / res).astype(int), 0, n - 1), weights)
    env = gaussian_filter1d(env, sigma=0.008 / res)
    env -= env.mean()
    spec = np.fft.rfft(env, 2 * n)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:n]
    ac /= ac[0] + 1e-12
    lag_axis = np.arange(n) * res

    def acv(lag: np.ndarray) -> np.ndarray:
        return np.interp(lag, lag_axis, ac, right=0.0)

    bpms = np.arange(bpm_range[0], bpm_range[1], 0.02)
    lags = 60.0 / bpms
    salience = acv(lags) + 0.5 * acv(2 * lags) + 0.25 * acv(4 * lags)
    prior = np.exp(-0.5 * (np.log2(bpms / prior_center) / prior_octaves) ** 2)
    best = int(np.argmax(salience * prior))
    bpm = float(bpms[best])
    alts = [b for b in (bpm / 2, bpm * 2) if bpm_range[0] <= b <= bpm_range[1]]
    return bpm, clamp01(float(acv(np.array([60 / bpm]))[0]) / 0.5), alts


def initial_phase(times: np.ndarray, weights: np.ndarray, period: float, steps: int = 200) -> float:
    """Beat phase that puts the most hit weight on the beat (±ONBEAT_WINDOW).

    A circular mean is not enough: syncopated kicks (trap's kick on the "a" of 3) or offbeat hats
    pull it away from the beat. Counting hits inside the on-beat window is robust to both.
    """
    phases = (times % period) / period
    best, best_s = 0.0, -1.0
    for c in np.arange(steps) / steps:
        d = np.abs((phases - c + 0.5) % 1.0 - 0.5)
        score = float(np.sum(weights * np.clip(1.0 - d / ONBEAT_WINDOW, 0.0, None)))
        if score > best_s:
            best, best_s = c, score
    return best * period


def track_beats(
    times: np.ndarray,
    weights: np.ndarray,
    period: float,
    phase: float,
    t_start: float,
    t_end: float,
    gain: float = 0.5,
    n_period: int = 8,
) -> np.ndarray:
    """PLL beat tracker over on-beat hits (±ONBEAT_WINDOW of a beat)."""
    b = phase - np.ceil((phase - t_start) / period) * period
    beats: list[float] = []
    p = period
    while b <= t_end + period:
        sel = np.abs(times - b) < ONBEAT_WINDOW * p
        if np.any(sel):
            b += gain * weighted_median(times[sel] - b, weights[sel])
        beats.append(b)
        if len(beats) >= 4:
            k = min(len(beats), n_period)
            p = float(
                np.clip(np.polyfit(np.arange(k), beats[-k:], 1)[0], 0.9 * period, 1.1 * period)
            )
        b += p
    return np.asarray(beats)


@dataclass
class GridFit:
    beats: np.ndarray  # fitted beat times for every tracked beat index
    offsets_ms: dict[str, float]  # systematic on-beat offset per instrument (reference = 0)
    residual_ms: float


def fit_tempo_model(
    tracked: np.ndarray,
    times: np.ndarray,
    weights: np.ndarray,
    inst: np.ndarray,
    reference: int | None,
    knot_every: float | None,
    iters: int = 6,
    smoothness: float = 10.0,
) -> GridFit:
    """Robust joint fit: t_hit = b(k) + delta_inst + noise, over hits near a beat.

    b(k) is linear (constant tempo) when knot_every is None, otherwise a cubic B-spline with a knot
    every `knot_every` beats (tempo that breathes). delta_reference = 0 anchors the grid
    (ADR-0003); the other instruments' systematic offsets get their own parameters, so a laid-back
    snare on 2 and 4 is measured instead of being absorbed into the grid.
    """
    from scipy.interpolate import BSpline

    n = len(tracked)
    period = float(np.median(np.diff(tracked)))
    voices = [*INSTRUMENTS, "pulse"]
    kf = np.interp(times, tracked, np.arange(n))
    k = np.clip(np.rint(kf).astype(int), 0, n - 1)
    near = np.abs(times - tracked[k]) < ONBEAT_WINDOW * period
    k, t, w, ii = k[near], times[near], weights[near], inst[near]

    def basis(kk: np.ndarray) -> np.ndarray:
        x = kk.astype(float)
        if knot_every is None or n < 3 * knot_every:
            return np.stack([np.ones_like(x), x], axis=1)
        inner = np.arange(knot_every, n - 1, knot_every, dtype=float)
        knots = np.r_[[0.0] * 4, inner, [n - 1.0] * 4]
        return BSpline.design_matrix(np.clip(x, 0, n - 1), knots, 3).toarray()

    b_hits = basis(k)
    nb = b_hits.shape[1]
    free = [j for j in range(len(voices)) if j != reference and np.sum(ii == j) >= 4]
    if reference is None and free:
        free = free[1:]  # ensemble anchor: the first present instrument is the reference
    onehot = (
        np.stack([(ii == j).astype(float) for j in free], axis=1) if free else np.zeros((len(t), 0))
    )
    design = np.concatenate([b_hits, onehot], axis=1)

    # Penalise the change of beat period from one beat to the next: b(k+1) - 2 b(k) + b(k-1).
    # It is zero for a constant tempo, and carries the tempo through stretches with no hits
    # (intros, breakdowns), where unpenalised spline coefficients would collapse to zero.
    if nb > 2 and n >= 3:
        curvature = np.diff(basis(np.arange(n)), n=2, axis=0)
        penalty = np.concatenate([curvature, np.zeros((n - 2, len(free)))], axis=1) * np.sqrt(
            smoothness
        )
    else:
        penalty = np.zeros((0, design.shape[1]))

    huber = np.ones(len(t))
    coef = np.zeros(design.shape[1])
    for _ in range(iters):
        sw = np.sqrt(w * huber)
        a_mat = np.concatenate([design * sw[:, None], penalty])
        rhs = np.concatenate([t * sw, np.zeros(len(penalty))])
        coef, *_ = np.linalg.lstsq(a_mat, rhs, rcond=None)
        r = t - design @ coef
        scale = 1.4826 * np.median(np.abs(r)) + 1e-4
        huber = np.minimum(1.0, 1.5 * scale / (np.abs(r) + 1e-9))
    beats = basis(np.arange(n)) @ coef[:nb]
    offsets = {voices[j]: float(coef[nb + i]) * 1000 for i, j in enumerate(free)}
    return GridFit(beats, offsets, float(1.4826 * np.median(np.abs(t - design @ coef))) * 1000)


def extend_beats(beats: np.ndarray, duration: float) -> np.ndarray:
    p = float(np.median(np.diff(beats)))
    if p <= 0:
        raise ValueError("beat grid is not increasing")
    p0, p1 = beats[1] - beats[0], beats[-1] - beats[-2]
    p0 = p0 if 0.5 * p < p0 < 2 * p else p
    p1 = p1 if 0.5 * p < p1 < 2 * p else p
    head = []
    t = beats[0]
    while t > 0:
        t -= p0
        head.append(t)
    tail = []
    t = beats[-1]
    while t < duration + p1:
        t += p1
        tail.append(t)
    return np.concatenate([np.asarray(head[::-1]), beats, np.asarray(tail)])


def hits_near_beats(beats: np.ndarray, times: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Sum of hit weights within ±ONBEAT_WINDOW of each beat."""
    out = np.zeros(len(beats))
    if len(times) == 0:
        return out
    period = np.median(np.diff(beats))
    idx = np.clip(
        np.round(np.interp(times, beats, np.arange(len(beats)))).astype(int), 0, len(beats) - 1
    )
    close = np.abs(times - beats[idx]) < ONBEAT_WINDOW * period
    np.add.at(out, idx[close], weights[close])
    return out


def _zscore(x: np.ndarray) -> np.ndarray:
    s = x.std()
    return (x - x.mean()) / s if s > 1e-9 else np.zeros_like(x)


# Sections change on downbeats: beat-to-beat loudness jumps (a drop, a breakdown, the song's first beat)
# mark the bar's "1". It breaks the ties drum patterns cannot: in four on the floor with a clap on 2 and 4, a
# grid shifted by two beats plays the same pattern (finding 24).
STRUCTURE_JUMP_DB = 6.0
STRUCTURE_MIN_JUMPS = 3


# The neural pulse (finding 31): on 500 real excerpts of ten genres it has the right beat far more often than
# hit autocorrelation, which only works where drums play the beat. Hits still set the exact time of each beat.
PULSE_WEIGHT = (
    0.15  # against 0..1 of a hit: it fills the stretches without drums, and yields to the kick
)
RUBATO_MS = 30.0
BAR_SIZES = (4, 3)
TEMPO_LIMITS = (40.0, 220.0)

TEMPO_FEATURES = (
    "neural",  # it is the neural tempo ...
    "neural_steady",  # ... weighted by how regular its beats are
    "neural_octave",  # half or double of it
    "own",  # it is the tempo the drum hits repeat at ...
    "own_salience",  # ... weighted by how strongly
    "own_octave",
    "distance",  # squared octaves from 110 BPM: people count beats in a narrow range
    "too_fast",  # octaves above 160
)
# Conditional logit over the candidates (GTZAN dev and GMD, finding 31).
TEMPO_WEIGHTS = np.array([0.89, 3.12, 2.12, 1.80, 0.68, 1.88, -2.10, -0.43])


def tempo_candidates(
    neural: BeatEvidence | None, own: tuple[float, float] | None
) -> tuple[list[float], np.ndarray]:
    """Every tempo worth considering and what speaks for it. own: (bpm, salience) from the hits."""
    near = lambda a, b: abs(a / b - 1) < 0.04  # noqa: E731
    bpms: list[float] = []
    if neural is not None:
        bpms += [neural.bpm * f for f in (1, 0.5, 2)]
    if own is not None:
        bpms += [own[0] * f for f in (1, 0.5, 2, 2 / 3, 3 / 2, 3 / 4, 4 / 3)]
    out: list[float] = []
    for b in bpms:
        if TEMPO_LIMITS[0] <= b <= TEMPO_LIMITS[1] and not any(near(b, x) for x in out):
            out.append(b)
    rows = []
    for b in out:
        n = neural is not None and near(b, neural.bpm)
        n8 = neural is not None and (near(b, neural.bpm * 2) or near(b, neural.bpm / 2))
        o = own is not None and near(b, own[0])
        o8 = own is not None and (near(b, own[0] * 2) or near(b, own[0] / 2))
        rows.append(
            [
                float(n),
                neural.regularity if n and neural is not None else 0.0,
                float(n8),
                float(o),
                own[1] if o and own is not None else 0.0,
                float(o8),
                float(np.log2(b / 110.0) ** 2),
                float(max(0.0, np.log2(b / 160.0))),
            ]
        )
    return out, np.asarray(rows).reshape(-1, len(TEMPO_FEATURES))


def choose_tempo(
    neural: BeatEvidence | None, own: tuple[float, float] | None
) -> tuple[float, float] | None:
    """(bpm, probability that a person would count that beat), or None without any evidence."""
    bpms, rows = tempo_candidates(neural, own)
    if not bpms:
        return None
    z = rows @ TEMPO_WEIGHTS
    p = np.exp(z - z.max())
    p /= p.sum()
    k = int(np.argmax(p))
    return bpms[k], float(p[k])


def beats_at(
    bpm: float, neural: BeatEvidence | None, times: np.ndarray, vel: np.ndarray, end: float
) -> np.ndarray:
    """A beat series at a tempo already chosen, led by the neural beats and by the hits."""
    if neural is None:
        period = 60.0 / bpm
        early = times < times[0] + 12.0
        sel = early if early.sum() >= 4 else np.ones(len(times), dtype=bool)
        phase = initial_phase(times[sel], vel[sel], period)
        return track_beats(times, vel, period, phase, times[0], times[-1])
    pulse = neural.pulse()
    level = 60.0 / float(np.median(np.diff(pulse))) / bpm
    if abs(level - 1) < 0.05:
        return pulse
    if abs(level - 2) < 0.1 and len(pulse) >= 16:  # it counts twice as fast: keep the stronger half
        near = np.rint(np.interp(neural.downbeats, pulse, np.arange(len(pulse)))).astype(int)
        ones = np.bincount(near % 2, minlength=2) / max(1, len(near))
        loud = hits_near_beats(pulse, times, vel)
        loud = np.array([loud[0::2].mean(), loud[1::2].mean()]) / (loud.mean() + 1e-9)
        return pulse[int(np.argmax(2 * ones + loud)) :: 2]
    if abs(level - 0.5) < 0.03:
        half = np.arange(2 * len(pulse) - 1) / 2
        return np.interp(half, np.arange(len(pulse)), pulse)
    # Another tempo, or a pulse that comes and goes: hold the tempo and follow.
    t = np.concatenate([neural.beats, neural.downbeats, times])
    w = np.concatenate(
        [np.full(len(neural.beats), 1.0), np.full(len(neural.downbeats), 1.0), 0.3 * vel]
    )
    order = np.argsort(t)
    t, w = t[order], w[order]
    early = t < t[0] + 12.0
    sel = early if early.sum() >= 8 else np.ones(len(t), dtype=bool)
    phase = initial_phase(t[sel], w[sel], 60.0 / bpm)
    return track_beats(t, w, 60.0 / bpm, phase, max(0.0, t[0]), min(end, t[-1]))


def structure_evidence(
    beats: np.ndarray, mix: np.ndarray, sr: int, jump_db: float = STRUCTURE_JUMP_DB
) -> np.ndarray:
    """Per beat: how far (dB) the loudness jumps entering it, above jump_db (0 otherwise)."""
    n = len(beats)
    level = np.full(n, np.nan)
    for i in range(n - 1):
        a, b = int(max(0.0, beats[i]) * sr), int(max(0.0, beats[i + 1]) * sr)
        if b > a and a < len(mix):
            level[i] = 10 * np.log10(np.mean(mix[a : min(b, len(mix))] ** 2) + 1e-12)
    jump = np.zeros(n)
    prev = level[:-1]
    cur = level[1:]
    # The first audible beat of the song counts as a jump from silence.
    d = np.where(np.isnan(prev), cur - (-90.0), cur - prev)
    d = np.nan_to_num(d, nan=0.0)
    jump[1:] = np.clip(np.abs(d) - jump_db, 0.0, None)
    return jump


def _bar_occupancy(beats: np.ndarray, hits: DrumHits, m: int) -> dict[str, np.ndarray]:
    """Per-instrument fraction of bars hitting each 16th step, with bars starting at beat m (mod 4)."""
    per_inst: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    bars_all = []
    for inst in INSTRUMENTS:
        t = hits.get(inst).times
        if len(t) == 0:
            continue
        i = np.clip(np.searchsorted(beats, t, side="right") - 1, 0, len(beats) - 2)
        phase = (t - beats[i]) / (beats[i + 1] - beats[i])
        k = np.rint(phase * 4).astype(int)
        beat = i + (k == 4)
        k = k % 4
        rel = beat - m
        bar = np.floor_divide(rel, 4)
        per_inst[inst] = (
            bar,
            (rel % 4) * 4 + k,
            hit_accents(hits.get(inst).level_db, inst),
        )
        bars_all.append(bar)
    if not bars_all:
        return {}
    allb = np.concatenate(bars_all)
    lo, hi = int(allb.min()), int(allb.max())
    n = hi - lo + 1
    counts = np.bincount(allb - lo, minlength=n)
    active = counts >= 3
    occ = {}
    for inst, (bar, step, accent) in per_inst.items():
        mat = np.zeros((n, STEPS))
        np.maximum.at(mat, (bar - lo, step), accent)
        occ[inst] = mat[active].mean(axis=0) if active.any() else np.zeros(STEPS)
    return occ


@dataclass
class BarEvidence:
    """What each cue says about every (beats per bar, first beat), one row per candidate."""

    candidates: list[tuple[int, int]]
    features: np.ndarray


BAR_FEATURES = (
    "neural_hits",  # share of the neural downbeats that fall on this 1
    "neural_covers",  # share of these 1s that have a neural downbeat
    "kick",  # kick on the 1, against the other beats
    "backbeat",  # snare on 2 and 4, against 1 and 3
    "onset",
    "harmony",  # chords change on the 1
    "pattern",  # best known drum pattern, read from this 1
    "structure",  # loudness jumps (drops, breakdowns) that land on this 1
    "is_3",
)


def bar_evidence(
    beats: np.ndarray,
    hits: DrumHits,
    mix: np.ndarray | None,
    sr: int,
    neural: BeatEvidence | None = None,
    sizes: tuple[int, ...] = BAR_SIZES,
) -> BarEvidence:
    kick, snare = hits.get("kick"), hits.get("snare")
    kick_s = _zscore(hits_near_beats(beats, kick.times, kick.velocity))
    snare_s = _zscore(hits_near_beats(beats, snare.times, snare.velocity))
    onset_s = harmony_s = np.zeros(len(beats))
    if mix is not None and len(mix) > sr:
        import librosa

        hop = 512
        frames = np.clip(librosa.time_to_frames(beats, sr=sr, hop_length=hop), 0, None)
        onset = librosa.onset.onset_strength(y=mix, sr=sr, hop_length=hop)
        chroma = librosa.feature.chroma_stft(y=mix, sr=sr, hop_length=hop, n_fft=4096)
        frames = np.clip(frames, 0, len(onset) - 1)
        onset_s = _zscore(onset[frames])
        # Harmonic change at each beat: chroma of the beat that starts vs the one that ends.
        seg = np.stack(
            [
                chroma[:, a : max(a + 1, b)].mean(1)
                for a, b in zip(frames[:-1], frames[1:], strict=True)
            ]
            + [chroma[:, frames[-1] :].mean(1) if frames[-1] < chroma.shape[1] else chroma[:, -1]],
            axis=0,
        )
        seg /= np.linalg.norm(seg, axis=1, keepdims=True) + 1e-9
        harmony_s = _zscore(np.r_[0.0, 1.0 - np.sum(seg[1:] * seg[:-1], axis=1)])

    idx = np.arange(len(beats))
    bpm = 60.0 / float(np.median(np.diff(beats)))
    structure = None
    if mix is not None and len(beats) > 64:
        jumps = structure_evidence(beats, mix, sr)
        if np.count_nonzero(jumps) >= STRUCTURE_MIN_JUMPS:
            structure = jumps / jumps.sum()
    ones = np.zeros(0, dtype=int)
    if neural is not None and len(neural.downbeats):
        at = np.interp(neural.downbeats, beats, idx)
        ones = np.unique(np.rint(at[np.abs(at - np.rint(at)) < 0.2]).astype(int))

    candidates, rows = [], []
    for size in sizes:
        for m in range(size):
            pos = (idx - m) % size
            first = pos == 0
            heard = first[ones[0] : ones[-1] + 1].sum() if len(ones) else 0

            def lead(f: np.ndarray, first: np.ndarray = first) -> float:
                return float(f[first].mean() - f[~first].mean())

            backbeat = pattern = 0.0
            if size == 4:
                if snare.times.size:
                    backbeat = float(
                        snare_s[np.isin(pos, (1, 3))].mean() - snare_s[np.isin(pos, (0, 2))].mean()
                    )
                # Only a near-perfect match says where the 1 is; on real records a loose one says nothing.
                score = best_template_score(_bar_occupancy(beats, hits, m), bpm)[0]
                pattern = max(0.0, score - 0.75) * 4
            candidates.append((size, m))
            rows.append(
                [
                    float(first[ones].mean()) if len(ones) else 0.0,
                    float(first[ones].sum() / heard) if heard else 0.0,
                    lead(kick_s),
                    backbeat,
                    lead(onset_s),
                    lead(harmony_s),
                    pattern,
                    float(structure[first].sum()) if structure is not None else 1 / size,
                    float(size == 3),
                ]
            )
    return BarEvidence(candidates, np.asarray(rows))


# Conditional logit over the seven candidates, fitted on GTZAN dev (scripts in docs/eval-notes.md, finding 31).
BAR_WEIGHTS = np.array([2.5, 2.0, 0.7, 0.4, 0.3, 0.5, 6.0, 1.5, -2.2])


def choose_bar(ev: BarEvidence) -> tuple[int, int, float, float]:
    """(beats per bar, first beat, probability of that 1, probability of that bar size)."""
    z = ev.features @ BAR_WEIGHTS
    p = np.exp(z - z.max())
    p /= p.sum()
    k = int(np.argmax(p))
    size, m = ev.candidates[k]
    same = np.array([c[0] == size for c in ev.candidates])
    return size, m, float(p[k]), float(p[same].sum())


# ---------------------------------------------------------------- analyzer


class GridConfig(AnalyzerConfig):
    bpm_min: float = 60.0
    bpm_max: float = 200.0
    prior_center_bpm: float = 120.0
    # Constant tempo if the breathing-tempo grid never strays more than this (p95-p5) from a
    # constant-tempo grid. A drummer playing to a click returns to it: 16-56 ms over a minute on the
    # Groove MIDI Dataset. A real tempo change accumulates: a 2 BPM ramp over 32 bars is ~62 ms,
    # 4 BPM ~174 ms (docs/eval-notes.md).
    click_drift_ms: float = 60.0
    bar_sizes: tuple[int, ...] = BAR_SIZES
    smoothing_beats: int = 8


@register
class GridAnalyzer(Analyzer):
    name = "grid"
    version = "0.6.1"
    requires = ("drums",)
    optional = ("beats",)
    config_model = GridConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> Grid:
        hits: DrumHits = inputs["drums"]
        cfg: GridConfig = self.config  # type: ignore[assignment]
        mix = ctx.audio.mono()
        return fit_grid(hits, ctx.audio.duration, cfg, mix, ctx.audio.sr, inputs.get("beats"))


SNAP_S = 0.01


def snap_to_whole_bpm(beats: np.ndarray) -> np.ndarray:
    """A tempo that ends the song within 10 ms of a whole number of BPM is that number: DAWs default to it."""
    n = len(beats)
    period = float(beats[-1] - beats[0]) / (n - 1)
    whole = 60.0 / round(60.0 / period)
    if abs(whole - period) * (n - 1) > SNAP_S:
        return beats
    middle = (n - 1) / 2
    return float(beats.mean()) + (np.arange(n) - middle) * whole


ALIGN_RANGE = 0.13  # beats: farther than this it is another subdivision, not a late pulse


def align_to_hits(pulse: np.ndarray, times: np.ndarray) -> np.ndarray:
    """Shift a pulse to where the hits around it really are.

    The neural beats of a whole song can sit 50 ms late (one of the first five tracks), at the edge of what
    the fit below accepts as "on the beat": it would then lock onto the wrong hits.
    """
    e = _phase_error(pulse, times)
    near = np.abs(e) < ALIGN_RANGE
    if near.sum() < 8 or near.sum() < 0.25 * len(pulse):
        return pulse
    e = e[near]
    shifts = np.arange(-ALIGN_RANGE, ALIGN_RANGE + 1e-9, 0.005)
    # Wide on purpose (the neural beats jitter by 20 ms): the many win, not the few loud ones
    # timed on their tail. The slight cost for moving keeps ties where the pulse was.
    score = [np.sum(np.exp(-0.5 * ((e - s) / 0.04) ** 2)) * (1 - abs(s)) for s in shifts]
    return pulse + shifts[int(np.argmax(score))] * float(np.median(np.diff(pulse)))


def _phase_error(beats: np.ndarray, times: np.ndarray) -> np.ndarray:
    """Distance of each time to its nearest beat, in beats (0.5 at most)."""
    at = np.interp(times, beats, np.arange(len(beats)))
    return at - np.rint(at)


def _anchor_to_median(
    beats: np.ndarray, ref_t: np.ndarray, ref_w: np.ndarray, period: float
) -> np.ndarray:
    """Shift the grid so the weighted median of the reference hits on beats is exactly 0 ms."""
    if len(ref_t) < 4:
        return beats
    idx = np.clip(
        np.rint(np.interp(ref_t, beats, np.arange(len(beats)))).astype(int), 0, len(beats) - 1
    )
    r = ref_t - beats[idx]
    close = np.abs(r) < ONBEAT_WINDOW * period
    if close.sum() < 4:
        return beats
    return beats + weighted_median(r[close], ref_w[close])


def fit_grid(
    hits: DrumHits,
    duration: float,
    cfg: GridConfig | None = None,
    mix: np.ndarray | None = None,
    sr: int = 44100,
    neural: BeatEvidence | None = None,
) -> Grid:
    cfg = cfg or GridConfig()
    times, vel, inst = hits.union()
    own = None
    if len(times) >= 16:
        limits = (cfg.bpm_min, cfg.bpm_max)
        own = estimate_tempo(times, vel, duration, limits, cfg.prior_center_bpm)[:2]
    chosen = choose_tempo(neural, own)
    if chosen is None:
        raise AnalyzerSkipped(
            f"no clear pulse and very few drum hits ({len(times)})",
            f"no se oye un pulso claro y hay muy pocos golpes de batería ({len(times)})",
        )
    bpm0, tempo_conf = chosen
    tracked = beats_at(bpm0, neural, times, vel, duration)
    if len(tracked) < 8:
        raise AnalyzerSkipped(
            "too few beats to build a grid", "muy pocos tiempos para armar una cuadrícula"
        )
    if neural is not None:
        kicks = hits.get("kick")
        if len(kicks) >= 0.25 * len(tracked):
            tracked = align_to_hits(tracked, kicks.times)
        times = np.concatenate([times, tracked])
        # Loud hits lead, but the many soft ones are not outvoted by a few very loud ones.
        vel = np.concatenate([0.3 + 0.7 * vel, np.full(len(tracked), PULSE_WEIGHT)])
        inst = np.concatenate([inst, np.full(len(tracked), len(INSTRUMENTS))])
    kick_mask = inst == INSTRUMENTS.index("kick")
    if neural is not None:
        # The kick anchors the grid only where it plays the beat (ADR-0003). In bossa or swing it does not.
        on = kick_mask & (np.abs(_phase_error(tracked, times)) < ONBEAT_WINDOW)
        if on.sum() < max(8, 0.1 * len(tracked)):
            kick_mask = np.zeros_like(kick_mask)

    # Joint tempo + per-instrument offset model, kick-anchored (ADR-0003). Fit both a constant
    # tempo and a breathing tempo; keep the constant one unless the tempo really moves.
    reference = INSTRUMENTS.index("kick") if kick_mask.sum() >= 8 else None
    anchor = "kick" if reference is not None else "ensemble"
    linear = fit_tempo_model(tracked, times, vel, inst, reference, None)
    smooth = fit_tempo_model(tracked, times, vel, inst, reference, float(cfg.smoothing_beats))
    # Judge "constant tempo" only where the reference instrument plays: in a breakdown the spline is
    # constrained by sparse percussion alone and wanders without the tempo moving (finding 17).
    active = hits_near_beats(tracked, times, vel) > 0
    if reference is not None:
        kick_active = hits_near_beats(tracked, times[kick_mask], vel[kick_mask]) > 0
        if kick_active.sum() >= 32:
            active = kick_active
    diff = (
        (smooth.beats - linear.beats)[active] if active.sum() >= 8 else smooth.beats - linear.beats
    )
    drift_p2p = float(np.percentile(diff, 95) - np.percentile(diff, 5)) * 1000
    click_locked = drift_p2p < cfg.click_drift_ms
    beats = linear.beats if click_locked else smooth.beats
    if not click_locked and neural is not None:
        # Rubato: no smooth curve follows it, so the beats are where they are heard.
        off = np.abs(smooth.beats - tracked)
        if np.median(off) > RUBATO_MS / 1000:
            beats = tracked
    lin_period = float(np.median(np.diff(linear.beats)))
    beats = _anchor_to_median(
        beats,
        times[kick_mask] if reference is not None else times,
        vel[kick_mask] if reference is not None else vel,
        lin_period,
    )
    if click_locked:
        beats = snap_to_whole_bpm(beats)
    beats = extend_beats(beats, duration)
    evidence = bar_evidence(beats, hits, mix, sr, neural, cfg.bar_sizes)
    size, first, db_conf, size_conf = choose_bar(evidence)
    bpm = 60.0 / float(np.median(np.diff(beats)))
    return Grid(
        beats=beats,
        downbeat_index=first,
        beats_per_bar=size,
        bpm=bpm,
        click_locked=bool(click_locked),
        drift_ms=drift_p2p,
        anchor=anchor,
        tempo_confidence=tempo_conf,
        downbeat_confidence=db_conf * tempo_conf,  # the 1 of a wrong beat is not the 1
        metre_confidence=size_conf,
        alternatives_bpm=[b for b in (bpm / 2, bpm * 2) if TEMPO_LIMITS[0] <= b <= TEMPO_LIMITS[1]],
    )
