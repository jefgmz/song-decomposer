"""The exported MIDI as notes in seconds of the audio, for the piano roll (docs/api.md §5)."""

from __future__ import annotations

from pathlib import Path

import mido


def read_notes(path: Path, bar_one_s: float) -> list[list[float]]:
    """[start_s, dur_s, pitch, velocity] by start time. mido applies the tempo map, so this holds for
    songs whose tempo breathes; bar_one_s moves MIDI time (0 = bar 1) to audio time."""
    if not path.exists():
        return []
    t = 0.0
    sounding: dict[tuple[int, int], tuple[float, int]] = {}
    out: list[list[float]] = []
    for m in mido.MidiFile(str(path)):
        t += m.time
        if m.type not in ("note_on", "note_off"):
            continue
        key = (m.channel, m.note)
        if key in sounding:
            start, vel = sounding.pop(key)
            out.append([round(start + bar_one_s, 4), round(max(t - start, 0.001), 4), m.note, vel])
        if m.type == "note_on" and m.velocity > 0:
            sounding[key] = (t, m.velocity)
    return sorted(out)


def notes(out_dir: Path, report: dict) -> dict[str, list[list[float]]]:
    bar1 = float((report.get("alignment") or {}).get("bar_one_audio_s") or 0.0)
    return {part: read_notes(out_dir / f"{part}.mid", bar1) for part in ("drums", "bass")}
