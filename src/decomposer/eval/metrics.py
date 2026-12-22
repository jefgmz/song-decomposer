"""Evaluation metrics: onset matching, timing error, and groove comparisons."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class OnsetScore:
    f1: float
    precision: float
    recall: float
    n_est: int
    n_ref: int
    timing_mae_ms: float  # median |error| of matched onsets, after removing the median bias
    bias_ms: float  # median (est - ref) of matched onsets


def match_onsets(est: np.ndarray, ref: np.ndarray, window: float) -> list[tuple[int, int]]:
    """Greedy one-to-one matching by increasing |dt| (equivalent to mir_eval's for sparse onsets)."""
    if len(est) == 0 or len(ref) == 0:
        return []
    pairs = []
    j0 = 0
    for i, t in enumerate(est):
        while j0 < len(ref) and ref[j0] < t - window:
            j0 += 1
        j = j0
        while j < len(ref) and ref[j] <= t + window:
            pairs.append((abs(t - ref[j]), i, j))
            j += 1
    pairs.sort()
    used_e, used_r, out = set(), set(), []
    for _, i, j in pairs:
        if i not in used_e and j not in used_r:
            used_e.add(i)
            used_r.add(j)
            out.append((i, j))
    return out


def onset_score(
    est: np.ndarray, ref: np.ndarray, window: float = 0.025, ignore: np.ndarray | None = None
) -> OnsetScore:
    """F-measure with a don't-care set: estimates within `window` of an ignored event are not FPs."""
    est = np.sort(np.asarray(est, dtype=float))
    ref = np.sort(np.asarray(ref, dtype=float))
    pairs = match_onsets(est, ref, window)
    matched = {i for i, _ in pairs}
    fp = len(est) - len(matched)
    if ignore is not None and len(ignore) and fp:
        ign = np.sort(ignore)
        for i in set(range(len(est))) - matched:
            k = np.searchsorted(ign, est[i])
            near = [ign[x] for x in (k - 1, k) if 0 <= x < len(ign)]
            if near and min(abs(est[i] - v) for v in near) <= window:
                fp -= 1
    tp = len(pairs)
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / len(ref) if len(ref) else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    if pairs:
        dt = np.array([est[i] - ref[j] for i, j in pairs]) * 1000
        bias = float(np.median(dt))
        mae = float(np.median(np.abs(dt - bias)))
    else:
        bias = mae = float("nan")
    return OnsetScore(f1, p, r, len(est), len(ref), mae, bias)


def abs_err(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return float(abs(a - b))
