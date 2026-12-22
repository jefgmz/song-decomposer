"""MIDI export that lands on the DAW grid.

The song's own beat grid becomes the MIDI tempo map, so every detected hit sits at its musical
position *plus* its real microtiming. Bar 1 of the file is the first bar that contains a hit; the
report says which second of the audio that is, to line the audio up in Ableton / FL Studio.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path

import mido
import numpy as np

from decomposer.analyzers.bars import song_bar_one
from decomposer.analyzers.drums import INSTRUMENTS, DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.groove import GrooveTemplate

PPQ = 960
# Percussion goes to Open Hi Conga (63): one lane for every perc voice; remap it in the Drum Rack.
GM_DRUMS = {"kick": 36, "snare": 38, "hihat": 42, "perc": 63}
DRUM_CHANNEL = 9  # GM channel 10
NOTE_TICKS = PPQ // 8


@dataclass(frozen=True)
class TickMap:
    """Seconds ↔ ticks through the beat grid (piecewise-linear in beat index, linear extrapolation)."""

    beats: np.ndarray
    bar_one: float  # beat index (may be fractional/negative via extrapolation) of tick 0

    def beat_index(self, t: np.ndarray) -> np.ndarray:
        t = np.asarray(t, dtype=float)
        idx = np.interp(t, self.beats, np.arange(len(self.beats)))
        p0 = self.beats[1] - self.beats[0]
        p1 = self.beats[-1] - self.beats[-2]
        idx = np.where(t < self.beats[0], (t - self.beats[0]) / p0, idx)
        return np.where(t > self.beats[-1], len(self.beats) - 1 + (t - self.beats[-1]) / p1, idx)

    def ticks(self, t: np.ndarray) -> np.ndarray:
        return np.rint((self.beat_index(t) - self.bar_one) * PPQ).astype(int)

    def seconds_at_bar_one(self) -> float:
        i = int(self.bar_one)
        if 0 <= i < len(self.beats):
            return float(self.beats[i])
        return float(self.beats[0] + (self.bar_one * (self.beats[1] - self.beats[0])))


def bar_one_index(grid: Grid, first_time: float) -> int:
    """Index of the downbeat that starts the bar containing the first event."""
    first_beat = int(
        np.searchsorted(grid.beats, first_time + 0.05 * (60 / grid.bpm), side="right") - 1
    )
    first_beat = max(first_beat, 0)
    return first_beat - ((first_beat - grid.downbeat_index) % grid.beats_per_bar)


def tick_map(grid: Grid, hits: DrumHits | None = None) -> TickMap:
    """Seconds → ticks with bar 1 at the bar containing the audio start (song_bar_one)."""
    return TickMap(grid.beats, song_bar_one(grid))


def _tempo_track(grid: Grid, tm: TickMap, name: str) -> mido.MidiTrack:
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name=name, time=0))
    track.append(
        mido.MetaMessage("time_signature", numerator=grid.beats_per_bar, denominator=4, time=0)
    )
    if grid.click_locked:
        track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(grid.bpm), time=0))
        return track
    # Breathing tempo: one tempo event per beat, so the DAW grid follows the performance.
    last = 0
    start = max(int(np.floor(tm.bar_one)), 0)
    if tm.bar_one < start:  # bar 1 starts before the first tracked beat: extrapolated tempo
        p0 = grid.beats[1] - grid.beats[0]
        track.append(mido.MetaMessage("set_tempo", tempo=int(round(p0 * 1e6)), time=0))
    for i in range(start, len(grid.beats) - 1):
        tick = int(round((i - tm.bar_one) * PPQ))
        if tick < 0:
            continue
        period = grid.beats[i + 1] - grid.beats[i]
        track.append(
            mido.MetaMessage("set_tempo", tempo=int(round(period * 1e6)), time=tick - last)
        )
        last = tick
    return track


def _notes_track(events: list[tuple[int, int, int]], name: str, channel: int) -> mido.MidiTrack:
    """events: (tick, note, velocity). Writes note_on/off pairs with delta times."""
    msgs: list[tuple[int, int, mido.Message]] = []
    for tick, note, vel in events:
        if tick < -PPQ // 8:  # before bar 1
            continue
        tick = max(tick, 0)  # a hit detected a hair before bar 1 still belongs to it
        msgs.append((tick, 1, mido.Message("note_on", channel=channel, note=note, velocity=vel)))
        msgs.append(
            (tick + NOTE_TICKS, 0, mido.Message("note_off", channel=channel, note=note, velocity=0))
        )
    msgs.sort(key=lambda m: (m[0], m[1]))  # note_off before note_on at the same tick
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name=name, time=0))
    last = 0
    for tick, _, msg in msgs:
        track.append(msg.copy(time=tick - last))
        last = tick
    return track


def write_drums_midi(
    hits: DrumHits, grid: Grid, path: Path, quantize_to: int | None = None
) -> TickMap:
    """Drums as GM MIDI. quantize_to = steps per beat (4 = 16ths, 3 = triplets) or None for real timing."""
    tm = tick_map(grid, hits)
    events = []
    for inst in (*INSTRUMENTS, "perc"):
        tr = hits.get(inst)
        if len(tr) == 0:
            continue
        ticks = tm.ticks(tr.times)
        if quantize_to:
            q = PPQ // quantize_to
            ticks = np.rint(ticks / q).astype(int) * q
        vels = np.clip(np.rint(1 + tr.velocity * 126), 1, 127).astype(int)
        events += [(int(t), GM_DRUMS[inst], int(v)) for t, v in zip(ticks, vels, strict=True)]
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    mid.tracks.append(_tempo_track(grid, tm, "Song Decomposer · tempo"))
    mid.tracks.append(_notes_track(events, "Drums", DRUM_CHANNEL))
    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(path))
    return tm


def write_groove_template_midi(template: GrooveTemplate, path: Path) -> None:
    """One bar, one note per step that has data, at the groove's timing and velocity.

    Ableton Live: drop it on a MIDI clip → right-click → Extract Groove(s) → it lands in the Groove Pool.
    """
    sub = template.steps_per_beat
    events = []
    for step, (off, vel, ok) in enumerate(
        zip(template.offsets_beats, template.velocities, template.has_data, strict=True)
    ):
        if not ok or vel <= 0:
            continue
        tick = int(round((step / sub + off) * PPQ))
        events.append((max(tick, 0), 37, int(np.clip(round(vel * 127), 1, 127))))
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    tempo = mido.MidiTrack()
    tempo.append(
        mido.MetaMessage("time_signature", numerator=template.beats_per_bar, denominator=4, time=0)
    )
    tempo.append(
        mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(template.reference_bpm), time=0)
    )
    mid.tracks.append(tempo)
    mid.tracks.append(_notes_track(events, "Groove Template", DRUM_CHANNEL))
    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(path))


def apply_groove(
    src: Path, template: GrooveTemplate, dst: Path, timing: float = 1.0, velocity: float = 0.0
) -> int:
    """Move a MIDI file's notes towards the groove (like Ableton's Groove Pool, but for any DAW).

    Assumes tick 0 is a bar start and the meter matches the template. timing/velocity in [0, 1].
    Returns the number of notes moved.
    """
    mid = mido.MidiFile(str(src))
    tpb = mid.ticks_per_beat
    sub = template.steps_per_beat
    steps = sub * template.beats_per_bar
    tvel = np.array(template.velocities)
    has = np.array(template.has_data)
    mean_v = float(tvel[has].mean()) if has.any() else 1.0
    moved = 0
    out = mido.MidiFile(type=mid.type, ticks_per_beat=tpb)
    for track in mid.tracks:
        abs_msgs: list[list] = []
        t = 0
        for msg in track:
            t += msg.time
            abs_msgs.append([t, msg])
        open_notes: dict[tuple[int, int], list[int]] = {}
        shift_of: dict[int, int] = {}
        offs_of: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for i, (tick, msg) in enumerate(abs_msgs):
            if msg.type == "note_on" and msg.velocity > 0:
                pos = tick / tpb
                bar_step = int(round(pos * sub)) % steps
                # The groove bends time: a note between two steps moves by the interpolated offset.
                # Snapping it to the nearest step crushed 32nd rolls and triplets.
                below = int(np.floor(pos * sub))
                frac = pos * sub - below
                off = template.offsets_beats
                shift = (1 - frac) * off[below % steps] + frac * off[(below + 1) % steps]
                new_tick = int(round((pos + timing * shift) * tpb))
                shift_of[i] = new_tick - tick
                open_notes.setdefault((msg.channel, msg.note), []).append(i)
                vel = msg.velocity
                if velocity > 0 and has[bar_step]:
                    vel = int(
                        np.clip(round(vel * (1 + velocity * (tvel[bar_step] / mean_v - 1))), 1, 127)
                    )
                abs_msgs[i] = [max(new_tick, 0), msg.copy(velocity=vel)]
                moved += 1
            elif msg.type in ("note_off", "note_on"):
                q = open_notes.get((msg.channel, msg.note))
                if q:
                    start = q.pop(0)
                    abs_msgs[i][0] = max(tick + shift_of[start], abs_msgs[start][0] + 1)
                    offs_of.setdefault((msg.channel, msg.note), []).append((start, i))
        # A note must end before the same pitch plays again, or the DAW cuts the second one short.
        ons_of: dict[tuple[int, int], list[int]] = {}
        for tick, msg in abs_msgs:
            if msg.type == "note_on" and msg.velocity > 0:
                ons_of.setdefault((msg.channel, msg.note), []).append(tick)
        for key, offs in offs_of.items():
            ons = sorted(ons_of[key])
            for start, off_i in offs:
                k = bisect.bisect_right(ons, abs_msgs[start][0])
                if k < len(ons):
                    abs_msgs[off_i][0] = min(abs_msgs[off_i][0], ons[k])
        end = [m for m in abs_msgs if m[1].type == "end_of_track"]

        def is_on(m: list) -> bool:
            return m[1].type == "note_on" and m[1].velocity > 0

        body = sorted(
            (m for m in abs_msgs if m[1].type != "end_of_track"), key=lambda m: (m[0], is_on(m))
        )
        new_track = mido.MidiTrack()
        last = 0
        for tick, msg in body:
            new_track.append(msg.copy(time=tick - last))
            last = tick
        if end:  # keep end_of_track last, after any note pushed later by the groove
            new_track.append(end[0][1].copy(time=max(end[0][0] - last, 0)))
        out.tracks.append(new_track)
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(str(dst))
    return moved
