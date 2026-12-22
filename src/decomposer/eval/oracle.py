"""Oracle inputs: the same downstream analyzers fed with ground-truth hits and grid.

Comparing analyzer(detected) against analyzer(truth) isolates detection + grid error from the
musical formula itself (PLAN §3.3): both sides use identical swing/placement definitions.
"""

from __future__ import annotations

import numpy as np

from decomposer.analyzers.drums import INSTRUMENTS, DrumHits, HitTrack
from decomposer.analyzers.grid import Grid, extend_beats


def oracle_hits(times: dict[str, np.ndarray], velocities: dict[str, np.ndarray]) -> DrumHits:
    tracks = {}
    for inst in (*INSTRUMENTS, *(k for k in times if k not in INSTRUMENTS)):
        t = np.asarray(times.get(inst, []), dtype=float)
        v = np.asarray(velocities.get(inst, []), dtype=float)
        order = np.argsort(t)
        tracks[inst] = HitTrack(t[order], 20 * np.log10(np.maximum(v[order], 1e-3)), v[order])
    return DrumHits(tracks, "oracle", 1.0)


def oracle_grid(
    beats: np.ndarray, duration: float, kick_times: np.ndarray, beats_per_bar: int = 4
) -> Grid:
    """True straight grid, anchored to the median on-beat kick (ADR-0003), first beat = downbeat."""
    beats = np.asarray(beats, dtype=float)
    period = float(np.median(np.diff(beats)))
    if len(kick_times) >= 4:
        idx = np.clip(np.searchsorted(beats, kick_times), 1, len(beats) - 1)
        nearest = np.where(
            np.abs(kick_times - beats[idx - 1]) < np.abs(kick_times - beats[idx]), idx - 1, idx
        )
        r = kick_times - beats[nearest]
        close = np.abs(r) < 0.1 * period
        if close.sum() >= 4:
            beats = beats + float(np.median(r[close]))
    first = beats[0]
    ext = extend_beats(beats, duration)
    head = int(np.argmin(np.abs(ext - first)))
    drift = float(np.ptp(np.diff(beats)) * len(beats) / 8 * 1000) if len(beats) > 2 else 0.0
    return Grid(
        beats=ext,
        downbeat_index=head % beats_per_bar,
        beats_per_bar=beats_per_bar,
        bpm=60.0 / period,
        click_locked=drift < 10.0,
        drift_ms=drift,
        anchor="kick",
        tempo_confidence=1.0,
        downbeat_confidence=1.0,
        alternatives_bpm=[],
    )
