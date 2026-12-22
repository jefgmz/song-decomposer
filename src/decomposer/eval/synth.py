"""Synthetic performances with exactly known ground truth.

Every timing, swing, offset, jitter and velocity is chosen by us, so any analyzer can be scored
against the truth. Patterns come from decomposer.rhythm.TEMPLATES (one source of truth).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

import numpy as np
from scipy.signal import butter, sosfilt

from decomposer.audio import Audio
from decomposer.rhythm import TEMPLATES_BY_KEY

SR = 44100
# Rolling bassline (A minor): step -> pitch in Hz.
ROLLING_BASS = {2: 55.0, 6: 55.0, 7: 82.41, 10: 65.41, 14: 55.0, 15: 73.42}


# ---------------------------------------------------------------- drum voices


def _t(dur: float, sr: int) -> np.ndarray:
    return np.arange(int(dur * sr)) / sr


def _fade(x: np.ndarray, sr: int, ms: float = 8.0) -> np.ndarray:
    """Fade the tail out: a truncated voice ends in a broadband click that looks like a hit."""
    n = min(len(x), int(sr * ms / 1000))
    x = x.copy()
    x[-n:] *= np.linspace(1.0, 0.0, n)
    return x


def kick(sr: int, rng: np.random.Generator) -> np.ndarray:
    t = _t(0.35, sr)
    f = 48 + 120 * np.exp(-t / 0.025)
    body = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.11)
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.0015) * 0.25
    return body + click


def kick_layered(sr: int, rng: np.random.Generator) -> np.ndarray:
    """Modern layered kick (tech house / urbano): a top layer whose pitch sweeps 600 -> 170 Hz, then a
    sub that only enters the 30-130 Hz band ~25 ms later. The sample start, and so the MIDI note, is
    the top's click; a detector anchored on the sub reads every kick ~25-30 ms late.
    Shape measured on a commercial tech house kick (docs/eval-notes.md, finding 16).
    """
    t = _t(0.4, sr)
    f_top = 170 + 430 * np.exp(-t / 0.006)
    top = np.sin(2 * np.pi * np.cumsum(f_top) / sr) * np.exp(-t / 0.03) * 0.7
    click = rng.standard_normal(len(t)) * np.exp(-t / 0.002) * 0.35
    d = 0.024
    ts = np.maximum(t - d, 0.0)
    sub = np.where(t >= d, np.sin(2 * np.pi * 52 * ts) * (1 - np.exp(-ts / 0.004)), 0.0)
    sub *= np.exp(-ts / 0.2)
    return top + click + sub


def snare(sr: int, rng: np.random.Generator) -> np.ndarray:
    t = _t(0.25, sr)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.04) * 0.6
    sos = butter(2, [1200, 9000], btype="bandpass", fs=sr, output="sos")
    noise = sosfilt(sos, rng.standard_normal(len(t))) * np.exp(-t / 0.06)
    return tone + noise * 1.4


def clap(sr: int, rng: np.random.Generator) -> np.ndarray:
    t = _t(0.3, sr)
    sos = butter(2, [900, 6000], btype="bandpass", fs=sr, output="sos")
    noise = sosfilt(sos, rng.standard_normal(len(t)))
    env = np.zeros_like(t)
    for d in (0.0, 0.009, 0.018):  # three hand claps; the onset is the first one
        env += np.where(t >= d, np.exp(-(t - d) / 0.006), 0.0)
    env += np.where(t >= 0.018, 0.6 * np.exp(-(t - 0.018) / 0.08), 0.0)
    return noise * env * 1.6


def rim(sr: int, rng: np.random.Generator) -> np.ndarray:
    t = _t(0.08, sr)
    sos = butter(2, [1500, 7000], btype="bandpass", fs=sr, output="sos")
    return (
        sosfilt(sos, rng.standard_normal(len(t))) * np.exp(-t / 0.012) * 1.5
        + np.sin(2 * np.pi * 820 * t) * np.exp(-t / 0.01) * 0.5
    )


def conga(sr: int, rng: np.random.Generator, freq: float = 330.0) -> np.ndarray:
    """Hand percussion: pitched skin with a short slap. Tonal, unlike a clap or a snare."""
    t = _t(0.25, sr)
    f = freq * (1 + 0.15 * np.exp(-t / 0.01))
    body = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.07)
    sos = butter(2, [1800, 5000], btype="bandpass", fs=sr, output="sos")
    slap = sosfilt(sos, rng.standard_normal(len(t))) * np.exp(-t / 0.004) * 0.6
    return body + slap


def hihat(sr: int, rng: np.random.Generator, open_: bool = False) -> np.ndarray:
    t = _t(0.3 if open_ else 0.08, sr)
    sos = butter(4, 7500, btype="highpass", fs=sr, output="sos")
    return sosfilt(sos, rng.standard_normal(len(t))) * np.exp(-t / (0.12 if open_ else 0.018)) * 0.7


def tom(sr: int, rng: np.random.Generator, freq: float = 140.0) -> np.ndarray:
    t = _t(0.4, sr)
    f = freq * (1 + 0.4 * np.exp(-t / 0.02))
    body = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.15)
    return body + rng.standard_normal(len(t)) * np.exp(-t / 0.003) * 0.15


def cymbal(sr: int, rng: np.random.Generator, decay: float = 0.6) -> np.ndarray:
    t = _t(min(1.5, 3 * decay), sr)
    sos = butter(2, 5000, btype="highpass", fs=sr, output="sos")
    return sosfilt(sos, rng.standard_normal(len(t))) * np.exp(-t / decay) * 0.5


def bass_note(sr: int, freq: float, dur: float) -> np.ndarray:
    t = _t(dur, sr)
    saw = 2 * ((freq * t) % 1.0) - 1
    x = 0.7 * np.sin(2 * np.pi * freq * t) + 0.3 * saw
    sos = butter(2, 400, btype="lowpass", fs=sr, output="sos")
    x = sosfilt(sos, x)
    env = np.minimum(1.0, t / 0.003) * np.exp(-t / 0.25)
    return x * env


def pad(sr: int, dur: float, freqs: tuple[float, ...]) -> np.ndarray:
    t = _t(dur, sr)
    x = sum(2 * ((f * t) % 1.0) - 1 for f in freqs) / len(freqs)
    sos = butter(2, 1800, btype="lowpass", fs=sr, output="sos")
    env = np.minimum(1.0, t / 1.5) * np.minimum(1.0, (dur - t) / 1.5)
    return sosfilt(sos, x) * env * 0.25


# ---------------------------------------------------------------- performance spec


@dataclass(frozen=True)
class GrooveSpec:
    name: str
    pattern: str
    bpm: float
    bars: int = 16
    hats: Literal["template", "8ths", "16ths", "offbeat", "none"] = "template"
    snare_voice: Literal["snare", "clap", "rim"] = "snare"
    kick_voice: Literal["classic", "layered"] = "classic"
    perc: Literal["none", "conga_rim"] = "none"  # extra percussion layer (truth class "perc")
    swing16: float = 50.0
    swing8: float = 50.0
    offsets_ms: dict[str, float] = field(default_factory=dict)
    jitter_ms: float = 0.0
    velocity_jitter: float = 0.05
    ghost_snares: bool = False
    hat_rolls: bool = False
    tempo_drift_bpm: float = 0.0  # linear ramp over the performance
    bass: Literal["none", "offbeat", "locked", "rolling"] = "none"
    bass_offset_ms: float = 0.0
    # Separator bleed: the bass also sounds in the drum stem at this level (dB re. the bass stem).
    # Demucs leaves bass notes in the drum stem on real tech house (finding 20).
    bass_bleed_db: float | None = None
    with_pad: bool = False
    seed: int = 0
    lead_in_s: float = 0.5


@dataclass
class Event:
    time: float
    inst: str  # kick | snare | hihat | perc | bass
    velocity: float
    bar: int
    step: int  # 0..15 within the bar
    deviation_ms: float  # time minus straight-grid time (includes swing, offset and jitter)
    voice: str = ""  # sound within the class: "conga" / "rim" for perc, the pitch in Hz for bass


@dataclass
class Performance:
    spec: GrooveSpec
    events: list[Event]
    beats: np.ndarray  # true straight-grid beat times
    key: str | None

    def times(self, inst: str) -> np.ndarray:
        return np.array([e.time for e in self.events if e.inst == inst])

    def velocities(self, inst: str) -> np.ndarray:
        return np.array([e.velocity for e in self.events if e.inst == inst])


def _step_phase(step: int, swing16: float, swing8: float) -> float:
    k = step % 4
    if k == 0:
        return 0.0
    if k == 2:
        return swing8 / 100.0
    if k == 1:
        return 0.5 * swing16 / 100.0
    return 0.5 + 0.5 * swing16 / 100.0


def _hat_steps(spec: GrooveSpec) -> tuple[int, ...]:
    tmpl = TEMPLATES_BY_KEY[spec.pattern]
    if spec.hats == "none":
        return ()
    if spec.hats == "16ths":
        return tuple(range(16))
    if spec.hats == "offbeat":
        return (2, 6, 10, 14)
    if spec.hats == "8ths" or tmpl.hihat is None:
        return tuple(range(0, 16, 2))
    return tuple(sorted(tmpl.hihat))


def generate(spec: GrooveSpec) -> Performance:
    rng = np.random.default_rng(spec.seed)
    tmpl = TEMPLATES_BY_KEY[spec.pattern]
    n_beats = spec.bars * 4 + 1
    bpms = spec.bpm + spec.tempo_drift_bpm * np.arange(n_beats) / max(n_beats - 1, 1)
    beats = spec.lead_in_s + np.concatenate([[0.0], np.cumsum(60.0 / bpms[:-1])])

    voices: list[tuple[str, int, float]] = []  # (inst, step, base velocity)
    perc_voice: dict[int, str] = {}
    if spec.perc == "conga_rim":
        # A tech house top loop: congas around the clap, a rim answering it. Never on 2 and 4.
        perc_voice = {3: "conga", 7: "conga", 10: "conga", 15: "conga", 6: "rim", 13: "rim"}
        voices += [("perc", st, 0.55 if v == "conga" else 0.45) for st, v in perc_voice.items()]
    for s in tmpl.kick:
        voices.append(("kick", s, 1.0))
    for s in tmpl.snare:
        voices.append(("snare", s, 0.95))
    for s in _hat_steps(spec):
        voices.append(("hihat", s, 0.8 if s % 4 == 0 else 0.6))
    if spec.ghost_snares:
        voices += [("snare", s, 0.12) for s in (7, 10, 15) if s not in tmpl.snare]

    events: list[Event] = []
    for bar in range(spec.bars):
        bar_voices = list(voices)
        if spec.hat_rolls and bar % 2 == 1:
            bar_voices = [v for v in bar_voices if not (v[0] == "hihat" and v[1] >= 12)]
        for inst, step, base_v in bar_voices:
            beat = bar * 4 + step // 4
            b0, b1 = beats[beat], beats[beat + 1]
            phase = _step_phase(step, spec.swing16, spec.swing8)
            straight = b0 + (step % 4) / 4 * (b1 - b0)
            t = b0 + phase * (b1 - b0)
            t += spec.offsets_ms.get(inst, 0.0) / 1000 + rng.normal(0, spec.jitter_ms) / 1000
            v = float(np.clip(base_v * (1 + rng.normal(0, spec.velocity_jitter)), 0.05, 1.0))
            voice = perc_voice.get(step, "") if inst == "perc" else ""
            events.append(Event(t, inst, v, bar, step, (t - straight) * 1000, voice))
        if spec.hat_rolls and bar % 2 == 1:
            b0, b1 = beats[bar * 4 + 3], beats[bar * 4 + 4]
            for j in range(6):  # 16th-note triplets on beat 4
                t = b0 + j / 6 * (b1 - b0) + rng.normal(0, spec.jitter_ms) / 1000
                straight_step = 12 + round(j / 6 * 4)
                straight = b0 + (straight_step - 12) / 4 * (b1 - b0)
                events.append(
                    Event(t, "hihat", 0.5, bar, straight_step % 16, (t - straight) * 1000)
                )
        if spec.bass != "none":
            steps = {
                "locked": sorted(tmpl.kick),
                "offbeat": [2, 6, 10, 14],
                # Rolling tech house bassline: off-beats plus a pickup a 16th before beats 1 and 3.
                "rolling": sorted(ROLLING_BASS),
            }[spec.bass]
            for step in steps:
                beat = bar * 4 + step // 4
                b0, b1 = beats[beat], beats[beat + 1]
                t = b0 + (step % 4) / 4 * (b1 - b0) + spec.bass_offset_ms / 1000
                t += rng.normal(0, spec.jitter_ms) / 1000
                note = f"{ROLLING_BASS[step]:.2f}" if spec.bass == "rolling" else ""
                events.append(Event(t, "bass", 0.9, bar, step, spec.bass_offset_ms, note))
    events.sort(key=lambda e: e.time)
    return Performance(spec, events, beats, "A minor" if spec.with_pad else None)


def render_events(
    events: list[Event],
    duration: float,
    sr: int = SR,
    seed: int = 0,
    snare_voice: str = "snare",
    bass_dur: float = 0.25,
    kick_voice: str = "classic",
) -> tuple[np.ndarray, np.ndarray]:
    """(drums, other) mono buffers. Instruments: kick snare hihat tom ride crash bass."""
    rng = np.random.default_rng(seed)
    n = int(duration * sr)
    drums, other = np.zeros(n), np.zeros(n)
    snare_fn = {"snare": snare, "clap": clap, "rim": rim}[snare_voice]
    kick_fn = {"classic": kick, "layered": kick_layered}[kick_voice]
    for e in events:
        if e.inst == "kick":
            x, buf = kick_fn(sr, rng), drums
        elif e.inst == "snare":
            x, buf = snare_fn(sr, rng), drums
        elif e.inst == "hihat":
            x, buf = hihat(sr, rng), drums
        elif e.inst == "perc":
            x, buf = (conga(sr, rng) if e.voice == "conga" else rim(sr, rng)), drums
        elif e.inst == "tom":
            x, buf = tom(sr, rng), drums
        elif e.inst in ("ride", "crash"):
            x, buf = cymbal(sr, rng, 0.35 if e.inst == "ride" else 0.9), drums
        elif e.inst == "bass":
            x, buf = bass_note(sr, float(e.voice or 55.0), bass_dur), other
        else:
            continue
        # A bass note needs a release of at least one period, or its note-off clicks like a hit.
        x = _fade(x, sr, 25.0 if e.inst == "bass" else 8.0)
        i = int(round(e.time * sr))
        if i < 0 or i >= n:
            continue
        m = min(len(x), n - i)
        buf[i : i + m] += e.velocity * x[:m]
    return drums, other


@dataclass
class Rendered:
    mix: Audio
    drums: Audio
    bass: Audio  # bass only: what a separator's bass stem should contain
    other: Audio  # bass + pad (empty if the spec has neither)


def render(perf: Performance, sr: int = SR) -> Rendered:
    dur = perf.beats[-1] + 1.0
    n = int(dur * sr)
    drums, other = render_events(
        perf.events,
        dur,
        sr,
        perf.spec.seed + 1,
        perf.spec.snare_voice,
        60.0 / perf.spec.bpm * 0.45,
        perf.spec.kick_voice,
    )
    bass = other.copy()
    if perf.spec.bass_bleed_db is not None:
        drums = drums + 10 ** (perf.spec.bass_bleed_db / 20) * bass
    if perf.spec.with_pad:
        chord = pad(sr, dur - 0.5, (220.0, 261.63, 329.63))
        start = int(0.25 * sr)
        other[start : start + len(chord)] += chord[: n - start]
    peak = max(np.abs(drums + other).max(), 1e-9) / 0.89
    return Rendered(
        Audio.from_mono((drums + other) / peak, sr),
        Audio.from_mono(drums / peak, sr),
        Audio.from_mono(bass / peak, sr),
        Audio.from_mono(other / peak, sr),
    )


# ---------------------------------------------------------------- scenario library

SCENARIOS: dict[str, GrooveSpec] = {
    s.name: s
    for s in (
        GrooveSpec(
            "tech_house_swing",
            "four_on_the_floor",
            125,
            hats="16ths",
            snare_voice="clap",
            swing16=56,
            offsets_ms={"snare": 4.0},
            jitter_ms=0.0,
            seed=1,
        ),
        GrooveSpec(
            "tech_house_mix",
            "four_on_the_floor",
            126,
            hats="offbeat",
            snare_voice="clap",
            bass="offbeat",
            with_pad=True,
            seed=2,
        ),
        GrooveSpec(
            "tech_house_layered_kick",
            "four_on_the_floor",
            126,
            hats="offbeat",
            snare_voice="clap",
            kick_voice="layered",
            bass="offbeat",
            with_pad=True,
            seed=9,
        ),
        GrooveSpec(
            "tech_house_perc",
            "four_on_the_floor",
            124,
            hats="offbeat",
            snare_voice="clap",
            kick_voice="layered",
            perc="conga_rim",
            swing16=54,
            bass="offbeat",
            with_pad=True,
            seed=10,
        ),
        GrooveSpec(
            "tech_house_bass_bleed",
            "four_on_the_floor",
            126,
            hats="offbeat",
            snare_voice="clap",
            bass="rolling",
            bass_bleed_db=-6.0,
            with_pad=True,
            seed=11,
        ),
        GrooveSpec("dembow", "dembow", 95, hats="8ths", swing16=52, jitter_ms=1.0, seed=3),
        GrooveSpec(
            "rock_live",
            "rock_backbeat",
            138,
            offsets_ms={"snare": 12.0, "hihat": -4.0},
            jitter_ms=7.0,
            tempo_drift_bpm=4.0,
            velocity_jitter=0.12,
            seed=4,
        ),
        GrooveSpec(
            "one_drop_shuffle",
            "one_drop",
            76,
            hats="8ths",
            snare_voice="rim",
            swing8=66.7,
            offsets_ms={"snare": 8.0},
            jitter_ms=4.0,
            seed=5,
        ),
        GrooveSpec(
            "trap_rolls", "trap", 140, hats="8ths", snare_voice="clap", hat_rolls=True, seed=6
        ),
        GrooveSpec(
            "hiphop_swing_ghosts",
            "pop_syncopated",
            92,
            hats="16ths",
            swing16=62,
            offsets_ms={"snare": 9.0},
            jitter_ms=3.0,
            ghost_snares=True,
            seed=7,
        ),
        GrooveSpec(
            "reggae_pocket",
            "rockers",
            74,
            hats="8ths",
            swing8=66.7,
            bass="locked",
            bass_offset_ms=10.0,
            jitter_ms=3.0,
            seed=8,
        ),
    )
}


def scenario(name: str, **overrides) -> GrooveSpec:
    return replace(SCENARIOS[name], **overrides)
