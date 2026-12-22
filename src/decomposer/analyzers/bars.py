"""Bar 1, defined once: the arrangement report, the UI, the MIDI files and the DAW stems all use it.

Bar 0 (shown as "compás 1") is the bar that contains the start of the audio. When the audio starts in the
middle of a bar, that bar begins a moment before second 0 and its time is extrapolated.
"""

from __future__ import annotations

import numpy as np

from decomposer.analyzers.grid import Grid


def song_bar_one(grid: Grid) -> float:
    return float(grid.bar_one())


def bar_starts(grid: Grid) -> np.ndarray:
    """Start times (s) of every full bar, plus the end of the last one: len = n_bars + 1.

    The first one can be negative (see the module docstring).
    """
    bpb = grid.beats_per_bar
    idx = np.arange(grid.bar_one(), len(grid.beats), bpb)
    period = float(grid.beats[1] - grid.beats[0])
    return np.where(idx >= 0, grid.beats[np.maximum(idx, 0)], grid.beats[0] + idx * period)


def bar_of(grid: Grid, t: np.ndarray) -> np.ndarray:
    """Bar index of each time (-1 before bar 0, n_bars after the last full bar)."""
    starts = bar_starts(grid)
    return np.searchsorted(starts, np.asarray(t, dtype=float), side="right") - 1
