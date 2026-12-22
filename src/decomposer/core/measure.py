"""Every reported fact carries a confidence. The report layer decides how to word it."""

from __future__ import annotations

import math
from typing import Generic, Literal, TypeVar

import numpy as np
from pydantic import BaseModel, Field

T = TypeVar("T")

Tier = Literal["high", "medium", "low"]


def confidence_tier(c: float) -> Tier:
    if c >= 0.8:
        return "high"
    if c >= 0.5:
        return "medium"
    return "low"


class Measured(BaseModel, Generic[T]):
    value: T
    confidence: float = Field(ge=0.0, le=1.0)
    unit: str | None = None
    note: str | None = None

    @property
    def tier(self) -> Tier:
        return confidence_tier(self.confidence)

    def __reduce__(self):
        # Parametrized generics (Measured[float]) are created at runtime and have no importable
        # name, so plain pickling fails. Rebuild through the base class: values are already valid.
        return (_rebuild_measured, (dict(self.__dict__),))


def _rebuild_measured(fields: dict) -> Measured:
    return Measured.model_construct(**fields)


def clamp01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


def count_confidence(n: int, half: float = 16.0) -> float:
    """Saturating confidence from sample size: n == half gives 0.5, n == 4*half gives ~0.94."""
    return clamp01(1.0 - 0.5 ** (n / half))


def within(tolerance: float, spread: float, n: int, floor: float) -> float:
    """Probability that a median of n values with this spread is off by less than tolerance.

    Not the textbook standard error alone: on real drummers part of the spread is the player changing what
    they do, and that does not average out. The 0.4 and each `floor` were fitted to the errors on GMD
    (finding 34).
    """
    sigma = math.sqrt(floor**2 + (0.4 * spread) ** 2 + (1.25 * spread) ** 2 / max(1, n))
    return clamp01(math.erf(tolerance / (math.sqrt(2) * sigma)))


def robust_sigma(x: np.ndarray) -> float:
    """Gaussian-consistent standard deviation from the median absolute deviation."""
    if len(x) == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def weighted_median(x: np.ndarray, w: np.ndarray) -> float:
    order = np.argsort(x)
    xs, ws = x[order], w[order]
    cw = np.cumsum(ws)
    return float(xs[np.searchsorted(cw, 0.5 * cw[-1])])
