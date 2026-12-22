"""Bass line as a MIDI file that lines up with drums.mid in the DAW.

Same tempo map and bar 1 as the drums MIDI (pass the TickMap that write_drums_midi returned), so
both files dropped at bar 1 of an Ableton / FL Studio project sit on the same grid. Notes keep their
real timing and length: nothing is quantised.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import mido
import numpy as np

from decomposer.analyzers.bars import song_bar_one
from decomposer.analyzers.grid import Grid
from decomposer.exporters.midi import PPQ, TickMap, _tempo_track

BASS_PROGRAM = 38  # GM "Synth Bass 1" (0-based program number; 33 = Electric Bass finger)
BASS_CHANNEL = 0
MIN_NOTE_TICKS = PPQ // 32  # a 128th note: shorter notes still need a visible length


def bass_tick_map(grid: Grid, notes: Sequence[tuple[float, float, int, int]]) -> TickMap:
    """Tick map for a bass-only export: the same bar 1 as every other export (audio start)."""
    return TickMap(grid.beats, song_bar_one(grid))


def write_bass_midi(
    notes: Sequence[tuple[float, float, int, int]],
    tick_map: TickMap,
    path: Path,
    *,
    grid: Grid,
    program: int = BASS_PROGRAM,
) -> int:
    """notes: (start_s, end_s, midi_pitch, velocity). Returns the number of notes written.

    Notes before bar 1 are dropped (within a 32nd before it they snap to bar 1), as in the drums MIDI.
    """
    events: list[tuple[int, int, mido.Message]] = []  # (tick, order, message)
    written = 0
    if len(notes):
        starts = tick_map.ticks(np.array([n[0] for n in notes]))
        ends = tick_map.ticks(np.array([n[1] for n in notes]))
        for (_, _, pitch, vel), a, b in zip(notes, starts, ends, strict=True):
            a, b = int(a), int(b)
            if a < -PPQ // 8:  # before bar 1
                continue
            a = max(a, 0)  # a note detected a hair before bar 1 still belongs to it
            b = max(b, a + MIN_NOTE_TICKS)
            note = int(np.clip(pitch, 0, 127))
            v = int(np.clip(vel, 1, 127))
            events.append(
                (a, 1, mido.Message("note_on", channel=BASS_CHANNEL, note=note, velocity=v))
            )
            events.append(
                (b, 0, mido.Message("note_off", channel=BASS_CHANNEL, note=note, velocity=0))
            )
            written += 1
    events.sort(key=lambda e: (e[0], e[1]))  # note_off before note_on at the same tick
    track = mido.MidiTrack()
    track.append(mido.MetaMessage("track_name", name="Bass", time=0))
    track.append(mido.Message("program_change", channel=BASS_CHANNEL, program=program, time=0))
    last = 0
    for tick, _, msg in events:
        track.append(msg.copy(time=tick - last))
        last = tick
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    mid.tracks.append(_tempo_track(grid, tick_map, "Song Decomposer · tempo"))
    mid.tracks.append(track)
    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(path))
    return written
