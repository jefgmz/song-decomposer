"""Groove MIDI Dataset (Magenta, CC BY 4.0): real drummers' microtiming, rendered with our kit.

We use the MIDI-only release (~4 MB) and render audio ourselves: timbres are synthetic, but the
timing, dynamics and feel are human, which is exactly what GrooveDNA must get right.
"""

from __future__ import annotations

import csv
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import mido
import numpy as np

from decomposer.core.cache import default_cache_dir
from decomposer.eval.synth import Event

GMD_URL = "https://storage.googleapis.com/magentadata/datasets/groove/groove-v1.0.0-midionly.zip"

# Roland TD-11 mapping used by GMD → our classes. ride/crash are scored as "hihat" (cymbals),
# toms are rendered but ignored when scoring (don't-care).
PITCH_MAP = {
    36: "kick",
    38: "snare",
    40: "snare",
    37: "snare",
    42: "hihat",
    22: "hihat",
    44: "hihat",
    46: "hihat",
    26: "hihat",
    51: "ride",
    59: "ride",
    53: "ride",
    49: "crash",
    55: "crash",
    57: "crash",
    52: "crash",
    43: "tom",
    58: "tom",
    47: "tom",
    45: "tom",
    50: "tom",
    48: "tom",
}
SCORE_CLASS = {
    "kick": "kick",
    "snare": "snare",
    "hihat": "hihat",
    "ride": "hihat",
    "crash": "hihat",
}


def gmd_dir() -> Path:
    return default_cache_dir() / "datasets" / "gmd"


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    root = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if not str(target).startswith(str(root)):
            raise ValueError(f"unsafe path in archive: {member.filename}")
    zf.extractall(dest)


def fetch_gmd(force: bool = False) -> Path:
    dest = gmd_dir()
    root = dest / "groove"
    if root.exists() and not force:
        return root
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / "groove-v1.0.0-midionly.zip"
    tmp = archive.with_suffix(".part")
    with urllib.request.urlopen(GMD_URL, timeout=60) as resp, tmp.open("wb") as f:
        shutil.copyfileobj(resp, f)
    tmp.replace(archive)
    with zipfile.ZipFile(archive) as zf:
        _safe_extract(zf, dest)
    archive.unlink()
    if not root.exists():
        raise FileNotFoundError(f"unexpected archive layout under {dest}")
    return root


def load_index(root: Path) -> list[dict[str, str]]:
    with (root / "info.csv").open() as f:
        return list(csv.DictReader(f))


def select(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    """4/4 grooves (not fills), spread round-robin across styles for a balanced sample."""
    beats = [r for r in rows if r["beat_type"] == "beat" and r["time_signature"] == "4-4"]
    by_style: dict[str, list[dict[str, str]]] = {}
    for r in sorted(beats, key=lambda r: r["id"]):
        by_style.setdefault(r["style"].split("/")[0], []).append(r)
    out: list[dict[str, str]] = []
    while len(out) < limit and any(by_style.values()):
        for style in sorted(by_style):
            if by_style[style] and len(out) < limit:
                out.append(by_style[style].pop(0))
    return out


@dataclass
class GmdPerformance:
    id: str
    style: str
    bpm: float
    events: list[Event]
    beats: np.ndarray  # true metronome grid
    duration: float

    def times(self, cls: str) -> np.ndarray:
        return np.array([e.time for e in self.events if SCORE_CLASS.get(e.inst) == cls])

    def velocities(self, cls: str) -> np.ndarray:
        return np.array([e.velocity for e in self.events if SCORE_CLASS.get(e.inst) == cls])

    def ignored(self) -> np.ndarray:
        return np.array([e.time for e in self.events if e.inst == "tom"])


def load_performance(root: Path, row: dict[str, str], max_seconds: float = 60.0) -> GmdPerformance:
    mid = mido.MidiFile(str(root / row["midi_filename"]))
    tpb = mid.ticks_per_beat
    tempo = 500000
    events: list[Event] = []
    tick = 0
    for msg in mido.merge_tracks(mid.tracks):
        tick += msg.time
        if msg.type == "set_tempo" and tick == 0:
            tempo = msg.tempo
        elif msg.type == "note_on" and msg.velocity > 0 and msg.note in PITCH_MAP:
            t = tick / tpb * tempo / 1e6
            if t > max_seconds:
                break
            step = tpb / 4
            dev = (tick - round(tick / step) * step) / tpb * tempo / 1e3
            events.append(Event(t, PITCH_MAP[msg.note], msg.velocity / 127, -1, -1, dev))
    period = tempo / 1e6
    end = max((e.time for e in events), default=0.0)
    beats = np.arange(0, end + 2 * period, period)
    return GmdPerformance(row["id"], row["style"], 60e6 / tempo, events, beats, end + 1.0)
