"""Synthetic scenes with known sound-design truth: sidechain depth/release, stereo image, bass notes.

Separate from eval.synth (drum performances) on purpose: these scenes build the separator's output
(Stems) and the grid directly, so SoundDNA and BassLine are scored without separation error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from scipy.signal import butter, sosfilt

from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.separation import Stems
from decomposer.audio import Audio
from decomposer.eval.oracle import oracle_grid, oracle_hits
from decomposer.eval.synth import kick

SR = 44100


def midi_hz(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69) / 12)


def bass_tone(sr: int, freq: float, dur: float, release_s: float = 0.02) -> np.ndarray:
    """Sustained synth bass: sine + a little saw, low-passed, ADSR (3 ms, 80 ms to 70 %, release)."""
    n = int((dur + release_s) * sr)
    t = np.arange(n) / sr
    saw = 2 * ((freq * t) % 1.0) - 1
    x = 0.75 * np.sin(2 * np.pi * freq * t) + 0.25 * saw
    x = sosfilt(butter(2, 500, btype="lowpass", fs=sr, output="sos"), x)
    env = np.minimum(1.0, t / 0.003) * (0.7 + 0.3 * np.exp(-t / 0.08))
    rel = np.clip((t - dur) / release_s, 0.0, 1.0)
    return x * env * (1.0 - rel)


def chord_pad(sr: int, n: int, freqs: tuple[float, ...], detune: float = 0.0) -> np.ndarray:
    """Sustained saw pad, 300 ms fade in/out. detune (ratio) decorrelates a second channel."""
    t = np.arange(n) / sr
    x = sum(2 * ((f * (1 + detune) * t + 0.37 * i) % 1.0) - 1 for i, f in enumerate(freqs))
    x = sosfilt(butter(2, 1800, btype="lowpass", fs=sr, output="sos"), x / len(freqs))
    fade = np.minimum(1.0, np.minimum(t, t[-1] - t) / 0.3)
    return 0.25 * x * fade


def ducking_gain(
    n: int, sr: int, kicks: np.ndarray, depth_db: float, release_ms: float, attack_ms: float = 2.0
) -> np.ndarray:
    """Linear gain of a sidechain compressor/shaper: dips to depth_db at each kick (linear ramp over
    attack_ms), then recovers exponentially in dB. release_ms = time from the kick to 90 % recovery
    (in dB), the definition SoundDNA reports."""
    t = np.arange(n) / sr
    idx = np.searchsorted(kicks, t, side="right") - 1
    since = np.where(idx >= 0, t - kicks[np.maximum(idx, 0)], np.inf)
    a = attack_ms / 1000
    tau = max(release_ms / 1000 - a, 1e-3) / np.log(10.0)
    g_db = np.where(
        since < a, depth_db * since / a, depth_db * np.exp(-np.maximum(since - a, 0) / tau)
    )
    g_db = np.where(np.isfinite(since), g_db, 0.0)
    return 10 ** (g_db / 20)


@dataclass(frozen=True)
class SoundScene:
    bpm: float = 126.0
    bars: int = 8
    duck_db: float | None = -8.0  # None: no sidechain
    release_ms: float = 120.0
    duck_targets: tuple[str, ...] = ("other",)
    bass: Literal["offbeat", "sustained", "none"] = "offbeat"
    pad: bool = True
    pad_width: Literal["wide", "mono"] = "wide"
    sub_stereo: bool = False  # the bass's right channel delayed 5 ms: sub out of phase
    seed: int = 0
    lead_in_s: float = 0.5


@dataclass
class SceneRender:
    mix: Audio
    stems: Stems
    grid: Grid
    hits: DrumHits
    beats: np.ndarray
    kicks: np.ndarray
    truth: dict[str, float | None] = field(default_factory=dict)


def render_scene(scene: SoundScene, sr: int = SR) -> SceneRender:
    rng = np.random.default_rng(scene.seed)
    period = 60.0 / scene.bpm
    n_beats = scene.bars * 4
    beats = scene.lead_in_s + np.arange(n_beats + 1) * period
    dur = beats[-1] + 1.0
    n = int(dur * sr)
    kicks = beats[:-1].copy()

    drums = np.zeros(n)
    for k in kicks:
        x = kick(sr, rng)
        i = int(round(k * sr))
        m = min(len(x), n - i)
        drums[i : i + m] += x[:m]

    bass = np.zeros(n)
    if scene.bass != "none":
        if scene.bass == "offbeat":
            events = [(b + 0.5 * period, 0.42 * period) for b in kicks]
        else:  # one note per bar, held across all four kicks
            events = [(beats[i], 4 * period - 0.03) for i in range(0, n_beats, 4)]
        for t0, d in events:
            x = 0.8 * bass_tone(sr, 55.0, d)
            i = int(round(t0 * sr))
            m = min(len(x), n - i)
            bass[i : i + m] += x[:m]

    chord = (220.0, 261.63, 329.63)
    start = int(0.25 * sr)
    pad_l, pad_r = np.zeros(n), np.zeros(n)
    if scene.pad:
        body = chord_pad(sr, n - start, chord)
        pad_l[start:] = body
        pad_r[start:] = (
            chord_pad(sr, n - start, chord, 0.004) if scene.pad_width == "wide" else body
        )

    if scene.duck_db is not None:
        g = ducking_gain(n, sr, kicks, scene.duck_db, scene.release_ms)
        if "other" in scene.duck_targets:
            pad_l, pad_r = pad_l * g, pad_r * g
        if "bass" in scene.duck_targets:
            bass = bass * g

    bass_r = bass
    if scene.sub_stereo:
        d = int(0.005 * sr)
        bass_r = np.concatenate([np.zeros(d), bass[:-d]])

    drums_st = np.stack([drums, drums])
    bass_st = np.stack([bass, bass_r])
    other_st = np.stack([pad_l, pad_r])
    mix = drums_st + bass_st + other_st
    peak = max(float(np.abs(mix).max()), 1e-9) / 0.89

    def a(x: np.ndarray) -> Audio:
        return Audio((x / peak).astype(np.float32), sr)

    stems = {"drums": a(drums_st), "other": a(other_st)}
    if scene.bass != "none":
        stems["bass"] = a(bass_st)
    grid = oracle_grid(beats, dur, kicks)
    hits = oracle_hits({"kick": kicks}, {"kick": np.ones(len(kicks))})
    truth: dict[str, float | None] = {
        "depth_db": scene.duck_db,
        "release_ms": scene.release_ms if scene.duck_db is not None else None,
    }
    return SceneRender(a(mix), Stems(stems, "synthetic", 1.0), grid, hits, beats, kicks, truth)


# ---------------------------------------------------------------- bass lines

# (beat position within the pattern, length in beats, MIDI pitch)
NoteSpec = tuple[float, float, int]

# Tech house riff in G# minor over two bars: root on the off-beats, minor third (B) and fifth.
RIFF_G_SHARP_MINOR: tuple[NoteSpec, ...] = (
    (0.5, 0.4, 32),
    (1.5, 0.4, 32),
    (2.5, 0.4, 35),
    (3.5, 0.3, 32),
    (4.5, 0.4, 32),
    (5.5, 0.4, 32),
    (6.5, 0.4, 39),
    (7.25, 0.5, 30),
)
# Walking line in A minor over eight different bars of quarter notes (no bar repeats): steps,
# the odd third, the leading tone G# into the last bar.
WALKING_A_MINOR: tuple[NoteSpec, ...] = tuple(
    (float(i), 0.9, p)
    for i, p in enumerate(
        (33, 35, 36, 38, 40, 38, 36, 35, 33, 31, 29, 28, 29, 31, 33, 35)
        + (36, 35, 33, 31, 33, 35, 36, 40, 38, 36, 35, 32, 33, 36, 35, 33)
    )
)
# Pedal on C with a major third pickup: eighths on C2, E2 once every two bars.
PEDAL_C_MAJOR: tuple[NoteSpec, ...] = tuple(
    (i * 0.5, 0.4, 40 if i == 14 else 36) for i in range(16)
)


@dataclass
class BassScene:
    stems: Stems
    grid: Grid
    notes: list[tuple[float, float, int]]  # truth: (start_s, end_s, MIDI pitch)


def render_bassline(
    pattern: tuple[NoteSpec, ...],
    bpm: float = 124.0,
    repeats: int = 4,
    pattern_beats: int = 8,
    sr: int = SR,
    lead_in_s: float = 0.5,
) -> BassScene:
    period = 60.0 / bpm
    n_beats = repeats * pattern_beats
    beats = lead_in_s + np.arange(n_beats + 1) * period
    dur = beats[-1] + 1.0
    n = int(dur * sr)
    x = np.zeros(n)
    truth = []
    for r in range(repeats):
        for pos, length, pitch in pattern:
            t0 = beats[0] + (r * pattern_beats + pos) * period
            d = length * period
            y = 0.8 * bass_tone(sr, midi_hz(pitch), d)
            i = int(round(t0 * sr))
            m = min(len(y), n - i)
            x[i : i + m] += y[:m]
            truth.append((t0, t0 + d, pitch))
    audio = Audio((x / (np.abs(x).max() / 0.89)).astype(np.float32)[None, :], sr)
    grid = oracle_grid(beats, dur, beats[:-1])
    return BassScene(Stems({"bass": audio}, "synthetic", 1.0), grid, truth)
