"""Low-end shape of a hit: tells a kick from a bass note that leaked into the drum stem.

A kick is a pitch drop: its body starts high (click/top, 80-250 Hz) and falls to its fundamental
(45-60 Hz) within ~50 ms. A bass note holds its pitch while it sounds. Separators (Demucs) leave
part of the bass in the drum stem, and those notes pass every level gate of the kick detector
(docs/eval-notes.md, finding 20).

Acoustic kicks hold their pitch too, but they die within ~100 ms, so a hit only counts as bass when
its pitch is flat *and* it is still sounding at full level after 100 ms.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import resample_poly

from decomposer.dsp.onsets import bandpass

LOW_BAND_HZ = (25.0, 300.0)
DOWNSAMPLE = 8
EARLY_S = (0.0, 0.04)  # contains the sweep: by 30-40 ms most kicks already sit on their fundamental
LATE_S = (0.06, 0.16)
MIN_LATE_S = 0.03  # shortest late window that still holds two periods of a 70 Hz note
NEXT_GUARD_S = 0.005
F0_RANGE_HZ = (30.0, 300.0)
MIN_PERIODICITY = 0.3  # normalised autocorrelation peak; below this the window has no clear pitch


def _f0(seg: np.ndarray, fs: float) -> float:
    seg = seg - seg.mean()
    energy = float(np.dot(seg, seg))
    if energy < 1e-12:
        return float("nan")
    ac = np.correlate(seg, seg, "full")[len(seg) - 1 :]
    lo = int(fs / F0_RANGE_HZ[1])
    hi = min(int(fs / F0_RANGE_HZ[0]), len(ac) - 1)
    if hi <= lo:
        return float("nan")
    k = lo + int(np.argmax(ac[lo:hi]))
    return fs / k if ac[k] > MIN_PERIODICITY * ac[0] else float("nan")


def _rms_db(seg: np.ndarray) -> float:
    return 20.0 * np.log10(np.sqrt(np.mean(seg**2)) + 1e-9) if len(seg) else -180.0


def low_end_shape(
    x: np.ndarray, sr: int, times: np.ndarray, onsets: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """(sweep, sustain_db) for each time.

    onsets: every low-band onset of the track (sorted). The late window ends before the next one, so
    a bass note a 16th before a kick is not measured on the kick's own sweep.

    sweep: early / late fundamental ratio (≈1 for a held note, ≥1.5 for a typical kick; NaN if either
    window has no clear pitch). sustain_db: late level minus early level in the low band (a bass note
    holds ≥ -6 dB, an acoustic kick has dropped ~10-20 dB).
    """
    y = resample_poly(bandpass(x, sr, *LOW_BAND_HZ), 1, DOWNSAMPLE)
    fs = sr / DOWNSAMPLE
    sweep = np.full(len(times), np.nan)
    sustain = np.full(len(times), np.nan)
    nxt = np.sort(onsets) if onsets is not None else np.array([])
    for i, t in enumerate(times):
        # The late window ends before the next onset, ignoring re-triggers inside the note itself
        # (beating between two bass notes re-triggers the detector 30-50 ms in). When that leaves
        # too little room, it starts right after the early window.
        end = t + LATE_S[1]
        j = np.searchsorted(nxt, t + EARLY_S[1] + MIN_LATE_S)
        if j < len(nxt):
            end = min(end, nxt[j] - NEXT_GUARD_S)
        start = t + LATE_S[0] if end - (t + LATE_S[0]) >= MIN_LATE_S else t + EARLY_S[1]
        e = y[max(0, int((t + EARLY_S[0]) * fs)) : int((t + EARLY_S[1]) * fs)]
        late = y[int(start * fs) : int(end * fs)]
        if len(late) < int(MIN_LATE_S * fs):
            continue
        sustain[i] = _rms_db(late) - _rms_db(e)
        f_e, f_l = _f0(e, fs), _f0(late, fs)
        if np.isfinite(f_e) and np.isfinite(f_l):
            sweep[i] = f_e / f_l
    return sweep, sustain
