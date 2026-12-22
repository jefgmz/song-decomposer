"""Synthetic full-length tracks with a known arrangement (sections, layers, transitions).

Used by the ArrangementMap and RoleMap tests: the stems are rendered part by part, so the separation
is perfect and the only error left is the analyzer's own. Voices come from `eval.synth`.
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
from decomposer.eval.synth import _fade, bass_note, clap, cymbal, hihat, kick, pad, snare

SectionSpec = tuple[str, int]  # (label, bars)

TECH_HOUSE_FORM: tuple[SectionSpec, ...] = (
    ("intro", 16),
    ("build", 8),
    ("drop", 16),
    ("breakdown", 16),
    ("build", 8),
    ("drop", 16),
    ("outro", 16),
)

# Which parts play in each section of the tech house form.
PARTS: dict[str, frozenset[str]] = {
    "intro": frozenset({"kick", "hats"}),
    "build": frozenset({"riser", "roll"}),  # + kick/hats when it follows the intro (see below)
    "drop": frozenset({"kick", "hats", "clap", "bass", "pad", "crash"}),
    "breakdown": frozenset({"pad"}),
    "outro": frozenset({"kick", "hats"}),
}

# A pop song: the voice leads, the chorus is the loud repeated part, the bridge changes melody.
SONG_FORM: tuple[SectionSpec, ...] = (
    ("intro", 8),
    ("verse", 16),
    ("chorus", 16),
    ("verse", 16),
    ("chorus", 16),
    ("bridge", 8),
    ("chorus", 16),
    ("outro", 8),
)
SONG_PARTS: dict[str, frozenset[str]] = {
    "intro": frozenset({"pad", "hats"}),
    "verse": frozenset({"kick_backbeat", "hats", "bass", "vocal_low"}),
    "chorus": frozenset({"kick_backbeat", "hats", "clap", "bass", "pad", "vocal_high", "crash"}),
    "bridge": frozenset({"pad", "vocal_bridge"}),
    "outro": frozenset({"pad"}),
}
VOCAL_MELODIES: dict[str, tuple[float, ...]] = {
    "vocal_low": (220.0, 246.94, 261.63, 246.94),
    "vocal_high": (329.63, 392.0, 440.0, 392.0),
    "vocal_bridge": (293.66, 349.23, 293.66, 261.63),
}


@dataclass(frozen=True)
class StructureSpec:
    form: tuple[SectionSpec, ...] = TECH_HOUSE_FORM
    bpm: float = 125.0
    sr: int = 22050
    seed: int = 0
    lead_in_s: float = 0.0  # like a released club track: the audio starts on the 1
    bass: Literal["offbeat", "locked", "none"] = "offbeat"
    bass_gain: float = 0.9
    pad_gain: float = 1.0
    lead_gain: float = 0.0  # a loud synth lead in "other" during the drops (protagonist tests)
    kick_out_before_drop: bool = True  # last bar of a build that keeps the kick drops it
    vocal_gain: float = 1.0
    parts: dict[str, frozenset[str]] = field(default_factory=lambda: dict(PARTS))


@dataclass
class StructureTruth:
    boundaries: list[int]  # bar index where each section starts (after the first)
    labels: list[str]
    kick_out_bars: list[int]  # first kickless bar of each kick-out
    riser_end_bars: list[int]  # bar where a riser ends (= the next section start)


@dataclass
class StructureTrack:
    mix: Audio
    stems: Stems
    grid: Grid
    hits: DrumHits
    truth: StructureTruth
    spec: StructureSpec


def _noise_riser(sr: int, dur: float, rng: np.random.Generator) -> np.ndarray:
    """White noise whose high-pass cutoff climbs 400 Hz -> 6 kHz and gain -24 -> 0 dB."""
    n = int(dur * sr)
    out = np.zeros(n)
    chunks = 16
    edges = np.linspace(0, n, chunks + 1).astype(int)
    for k in range(chunks):
        a, b = edges[k], edges[k + 1]
        frac = (k + 0.5) / chunks
        fc = 400 * (6000 / 400) ** frac
        sos = butter(2, fc, btype="highpass", fs=sr, output="sos")
        seg = sosfilt(sos, rng.standard_normal(b - a + 2048))[2048:]
        out[a:b] = seg * 10 ** ((-24 + 24 * frac) / 20) * 0.35
    return out


def _lead(sr: int, dur: float, freqs: tuple[float, ...]) -> np.ndarray:
    """A plucky saw lead: one note per 8th, cycling through `freqs`."""
    n = int(dur * sr)
    out = np.zeros(n)
    step = n // (len(freqs) * 4)
    for i in range(len(freqs) * 4):
        f = freqs[i % len(freqs)]
        t = np.arange(step) / sr
        x = (2 * ((f * t) % 1.0) - 1) * np.exp(-t / 0.12)
        out[i * step : i * step + step] += x
    sos = butter(2, 3500, btype="lowpass", fs=sr, output="sos")
    return sosfilt(sos, out) * 0.35


def _voice(sr: int, dur: float, melody: tuple[float, ...]) -> np.ndarray:
    """A sung-ish line: one note per beat with vibrato, a buzzy source through two formants."""
    n = int(dur * sr)
    out = np.zeros(n)
    step = n // len(melody)
    for i, f in enumerate(melody):
        t = np.arange(step) / sr
        f_t = f * (1 + 0.012 * np.sin(2 * np.pi * 5.5 * t))
        ph = 2 * np.pi * np.cumsum(f_t) / sr
        src = sum(np.sin(k * ph) / k for k in range(1, 12))
        env = np.minimum(1.0, t / 0.04) * np.minimum(1.0, (t[-1] - t + 1e-3) / 0.06)
        out[i * step : i * step + step] = src * env
    y = np.zeros(n)
    for fc, bw, g in ((700.0, 300.0, 1.0), (1200.0, 400.0, 0.6)):
        sos = butter(2, [fc - bw / 2, fc + bw / 2], btype="bandpass", fs=sr, output="sos")
        y += g * sosfilt(sos, out)
    return y * 0.8


def render_structure(spec: StructureSpec | None = None) -> StructureTrack:
    spec = spec or StructureSpec()
    sr = spec.sr
    rng = np.random.default_rng(spec.seed)
    period = 60.0 / spec.bpm
    n_bars = sum(b for _, b in spec.form)
    beats = spec.lead_in_s + period * np.arange(n_bars * 4 + 1)
    dur = float(beats[-1] + 1.0)
    n = int(dur * sr)
    buf = {s: np.zeros(n) for s in ("drums", "bass", "other", "vocals")}
    times: dict[str, list[float]] = {"kick": [], "snare": [], "hihat": [], "perc": []}
    vel: dict[str, list[float]] = {k: [] for k in times}

    def put(stem: str, x: np.ndarray, t: float, gain: float = 1.0) -> None:
        i = int(round(t * sr))
        if 0 <= i < n:
            m = min(len(x), n - i)
            buf[stem][i : i + m] += gain * x[:m]

    def hit(inst: str, stem_inst: str, x: np.ndarray, t: float, v: float) -> None:
        put("drums", _fade(x, sr), t, v)
        times[stem_inst].append(t)
        vel[stem_inst].append(v)

    starts: list[int] = []
    labels: list[str] = []
    kick_outs: list[int] = []
    riser_ends: list[int] = []
    bar = 0
    for k, (label, length) in enumerate(spec.form):
        starts.append(bar)
        labels.append(label)
        parts = set(spec.parts.get(label, frozenset()))
        prev = spec.form[k - 1][0] if k > 0 else None
        if label == "build" and prev in ("intro", "drop", None):
            parts |= {"kick", "hats"}
        next_is_drop = k + 1 < len(spec.form) and spec.form[k + 1][0] == "drop"
        for j in range(length):
            b = bar + j
            t0 = beats[b * 4]
            kick_here = "kick" in parts
            if label == "build" and "kick" in parts and spec.kick_out_before_drop and next_is_drop:
                if j == length - 1:
                    kick_here = False
                    kick_outs.append(b)
            for q in range(4):
                tb = beats[b * 4 + q]
                if kick_here or ("kick_backbeat" in parts and q in (0, 2)):
                    hit("kick", "kick", kick(sr, rng), tb, 1.0)
                if "hats" in parts:
                    hit("hihat", "hihat", hihat(sr, rng), tb + period / 2, 0.6)
                if "clap" in parts and q in (1, 3):
                    hit("snare", "snare", clap(sr, rng), tb, 0.8)
                if "bass" in parts and spec.bass != "none":
                    tn = tb + (period / 2 if spec.bass == "offbeat" else 0.0)
                    note = bass_note(sr, 55.0 if q % 2 == 0 else 65.41, period * 0.45)
                    put("bass", _fade(note, sr, 25.0), tn, spec.bass_gain)
            if "roll" in parts:
                # Snare roll: quarters, then 8ths, then 16ths in the last two bars.
                per_beat = 1 if j < length // 2 else (2 if j < length - 2 else 4)
                for q in range(4 * per_beat):
                    tq = t0 + q * period / per_beat
                    v = 0.3 + 0.5 * (j + q / (4 * per_beat)) / length
                    hit("snare", "snare", snare(sr, rng), tq, v)
            if "crash" in parts and j == 0:
                put("drums", cymbal(sr, rng, 0.9), t0, 0.8)
        seg_t0, seg_t1 = beats[bar * 4], beats[(bar + length) * 4]
        if "pad" in parts:
            x = pad(sr, seg_t1 - seg_t0, (220.0, 261.63, 329.63))
            put("other", x, seg_t0, 1.6 * spec.pad_gain)
        if "riser" in parts:
            put("other", _noise_riser(sr, seg_t1 - seg_t0, rng), seg_t0)
            riser_ends.append(bar + length)
        for part, melody in VOCAL_MELODIES.items():
            if part in parts:
                for j in range(length):
                    tv = beats[(bar + j) * 4]
                    put("vocals", _voice(sr, 4 * period, melody), tv, spec.vocal_gain)
        if label == "drop" and spec.lead_gain > 0:
            for j in range(length):
                tl = beats[(bar + j) * 4]
                put(
                    "other",
                    _lead(sr, 4 * period, (440.0, 523.25, 659.25, 587.33)),
                    tl,
                    spec.lead_gain,
                )
        bar += length

    stems = {s: Audio.from_mono(buf[s].astype(np.float32), sr) for s in buf}
    mix = Audio.from_mono(sum(buf.values()).astype(np.float32), sr)
    hits = oracle_hits(
        {k: np.array(v) for k, v in times.items()}, {k: np.array(v) for k, v in vel.items()}
    )
    grid = oracle_grid(beats, dur, np.array(times["kick"]))
    truth = StructureTruth(starts[1:], labels, kick_outs, riser_ends)
    return StructureTrack(mix, Stems(stems, "synthetic", 1.0), grid, hits, truth, spec)
