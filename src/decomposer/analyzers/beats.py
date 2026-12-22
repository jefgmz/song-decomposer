"""A second opinion on tempo and downbeats from a neural beat tracker (Beat This!, MIT).

Foscarin, Schlüter and Widmer, "Beat This! Accurate Beat Tracking Without DBN Postprocessing", ISMIR 2024.
It never replaces the grid: our hits time a beat to under a millisecond, this model to ~20 ms. It settles
the two questions drum hits alone leave open (finding 26): which of two tempos in a 3:2 or 4:3 relation is
the beat, and which beat is the 1. Optional: without the package or its 8 MB model, the grid decides alone.
"""

from __future__ import annotations

import functools
import importlib.util
import logging
from dataclasses import dataclass
from typing import Any

import numpy as np

from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerSkipped,
    register,
)

log = logging.getLogger(__name__)


@dataclass
class BeatEvidence:
    beats: np.ndarray
    downbeats: np.ndarray
    bpm: float  # median beat period
    regularity: float  # fraction of beat periods within 10% of the median

    @classmethod
    def from_times(cls, beats: np.ndarray, downbeats: np.ndarray) -> BeatEvidence | None:
        beats, downbeats = np.asarray(beats, float), np.asarray(downbeats, float)
        if len(beats) < 8:
            return None
        period = np.diff(beats)
        med = float(np.median(period))
        regular = np.abs(period / med - 1) < 0.1
        # Two alternating periods can leave none near the median.
        steady = float(period[regular].mean()) if regular.any() else med
        return cls(beats, downbeats, 60.0 / steady, float(regular.mean()))

    def pulse(self) -> np.ndarray:
        """The beats as one unbroken series: gaps filled in, doubled beats dropped."""
        t = self.beats
        period = float(np.median(np.diff(t)))
        index, kept, recent = [0], [t[0]], [period]
        for x in t[1:]:
            p = float(np.median(recent[-8:]))
            steps = round((x - kept[-1]) / p)
            if steps < 1:  # closer than half a beat to the last one
                continue
            if steps == 1:
                recent.append(x - kept[-1])
            index.append(index[-1] + steps)
            kept.append(x)
        return np.interp(np.arange(index[-1] + 1), index, kept)


def available() -> bool:
    return importlib.util.find_spec("beat_this") is not None


@functools.lru_cache(maxsize=1)
def _tracker():
    from beat_this.inference import Audio2Beats

    from decomposer.core.weights import beat_this_checkpoint

    # A local path: beat_this then loads it with weights_only, which cannot run code.
    return Audio2Beats(checkpoint_path=str(beat_this_checkpoint()), device="cpu", dbn=False)


def track(x: np.ndarray, sr: int) -> BeatEvidence | None:
    """Beat This! on a mono signal, or None when it is not installed, not downloadable or finds no pulse."""
    if not available():
        return None
    try:
        tracker = _tracker()
    except (ValueError, OSError) as e:
        log.warning("Beat This! model not available: %s", e)
        return None
    return BeatEvidence.from_times(*tracker(x, sr))


@register
class NeuralBeats(Analyzer):
    name = "beats"
    version = "0.1.0"

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> BeatEvidence:
        ev = track(ctx.audio.mono(), ctx.audio.sr)
        if ev is None:
            raise AnalyzerSkipped(
                "no second opinion: the tempo and the 1 come from the drums alone",
                "sin segunda opinión: el tempo y el 1 salen solo de la batería",
            )
        return ev
