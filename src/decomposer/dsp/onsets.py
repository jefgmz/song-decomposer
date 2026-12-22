"""High-precision onset detection on band-limited signals.

Two bands per source:
- a narrow *detection* band that discriminates the source (kick vs snare vs hats);
- a wider *refinement* band whose short filter ringing lets us time the attack to well under a millisecond.

All filters are zero-phase (sosfiltfilt): a causal filter would delay low bands more than high bands
and bias the kick-vs-snare offsets that GrooveDNA reports.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.fft import next_fast_len
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, find_peaks, hilbert, sosfiltfilt

FRAME_S = 0.002  # resolution of the coarse detection function


@dataclass(frozen=True)
class OnsetParams:
    detect_band: tuple[float, float]
    refine_band: tuple[float, float]
    detect_smooth_ms: float = 3.0
    refine_smooth_ms: float = 1.0
    rise_window_ms: float = 10.0
    min_rise_db: float = 6.0
    min_ioi_ms: float = 28.0
    gate_db: float = -40.0  # relative to the loudest part of the band
    refine_fraction: float = 0.2  # onset = where the attack crosses 20% of its rise
    detect_order: int = 4  # steeper detection filters reject neighbouring instruments' bodies
    # Optional third stage for layered sources (modern kicks): the detection band finds the body, but
    # the sample starts with a top/click layer up to tens of ms earlier. Search back for that attack.
    attack_band: tuple[float, float] | None = None
    attack_lookback_ms: float = 40.0
    attack_min_rise_db: float = 10.0
    attack_gate_db: float = -30.0  # attack peak relative to the attack band's loudest part
    attack_smooth_ms: float = 0.5


@dataclass
class BandOnsets:
    times: np.ndarray  # seconds, refined
    level_db: np.ndarray  # peak level in the detection band
    frame_db: np.ndarray  # detection-band level curve (for cross-band lookups)
    frame_s: float  # exact frame period of frame_db (hop / sr, not the nominal FRAME_S)


def bandpass(x: np.ndarray, sr: int, lo: float, hi: float, order: int = 4) -> np.ndarray:
    hi = min(hi, 0.95 * sr / 2)
    if lo <= 0:
        sos = butter(order, hi, btype="lowpass", fs=sr, output="sos")
    else:
        sos = butter(order, [lo, hi], btype="bandpass", fs=sr, output="sos")
    return sosfiltfilt(sos, x)


def envelope(y: np.ndarray, sr: int, smooth_ms: float) -> np.ndarray:
    n = len(y)
    env = np.abs(hilbert(y, N=next_fast_len(n)))[:n]
    w = max(1, int(round(sr * smooth_ms / 1000)))
    if w > 1:
        env = uniform_filter1d(env, w, mode="nearest")  # centred → zero-phase
    return env


def frame_levels_db(env: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """Max-pooled level in dB and the exact frame period in seconds."""
    hop = max(1, int(round(sr * FRAME_S)))
    n = len(env) // hop
    frames = env[: n * hop].reshape(n, hop).max(axis=1)
    return 20.0 * np.log10(frames + 1e-10), hop / sr


def level_at(
    frame_db: np.ndarray,
    frame_s: float,
    times: np.ndarray,
    pre_s: float = 0.002,
    post_s: float = 0.025,
) -> np.ndarray:
    """Peak level (dB) of a frame-level curve in a window around each time."""
    out = np.full(len(times), -200.0)
    n = len(frame_db)
    for i, t in enumerate(times):
        a = max(0, int((t - pre_s) / frame_s))
        b = min(n, int(np.ceil((t + post_s) / frame_s)) + 1)
        if b > a:
            out[i] = frame_db[a:b].max()
    return out


def added_level_at(
    frame_db: np.ndarray,
    frame_s: float,
    times: np.ndarray,
    pre_s: tuple[float, float] = (0.020, 0.003),
    post_s: float = 0.025,
) -> np.ndarray:
    """Energy *added* to a band at each time (dB): post-peak energy minus the pre-onset floor.

    Unlike a plain level, a decaying tail of an earlier sound adds nothing, so this isolates what
    actually happens in the band at that instant (a new hit, or leakage from another instrument).
    """
    out = np.full(len(times), -200.0)
    n = len(frame_db)
    for i, t in enumerate(times):
        a = max(0, int((t - pre_s[0]) / frame_s))
        b = max(a + 1, int((t - pre_s[1]) / frame_s))
        c = max(0, int((t - 0.002) / frame_s))
        d = min(n, int(np.ceil((t + post_s) / frame_s)) + 1)
        if d <= c:
            continue
        post = frame_db[c:d].max()
        pre = frame_db[a:b].min() if b <= n and b > a else -200.0
        added = 10 ** (post / 10) - 10 ** (pre / 10)
        out[i] = 10 * np.log10(added) if added > 0 else -200.0
    return out


def _first_crossing(env: np.ndarray, m: int, p: int, fraction: float) -> float:
    """First upward crossing of base + fraction*(peak - base) between valley m and peak p (samples)."""
    base, peak = env[m], env[p]
    if peak <= base:
        return float(p)
    thr = base + fraction * (peak - base)
    above = np.nonzero(env[m : p + 1] >= thr)[0]
    j = m + int(above[0])
    if j <= m:
        return float(m)
    y0, y1 = env[j - 1], env[j]
    frac = (thr - y0) / (y1 - y0) if y1 > y0 else 1.0
    return j - 1 + frac


def refine_onset(env: np.ndarray, sr: int, t_coarse: float, fraction: float) -> float:
    """Attack time on a detection envelope.

    Find the local peak, then the deepest valley before it (the silence or decaying tail that precedes
    the hit), and return the FIRST upward crossing of base + fraction*(peak-base) after that valley.
    "First" rather than "last" matters for multi-burst sounds (claps, flams): the perceived onset is
    the first burst, while the envelope maximum is often the last one.
    """
    n = len(env)
    a = max(0, int((t_coarse - 0.012) * sr))
    b = min(n - 1, int((t_coarse + 0.020) * sr))
    if b - a < 3:
        return t_coarse
    p = a + int(np.argmax(env[a:b]))
    c = max(0, p - int(0.035 * sr))
    m = c + int(np.argmin(env[c : p + 1]))
    return _first_crossing(env, m, p, fraction) / sr


def refine_near(
    env: np.ndarray,
    sr: int,
    t_anchor: float,
    fraction: float,
    pre_s: float = 0.008,
    post_s: float = 0.015,
) -> float:
    """Sub-millisecond attack time on a wide-band envelope, constrained to a window around an anchor.

    The anchor comes from the instrument's own detection band, so a neighbouring instrument that is
    loud in the wide band (a hat 20 ms before a laid-back snare) cannot capture the onset.
    """
    n = len(env)
    lo = max(0, int((t_anchor - pre_s) * sr))
    mid = min(n - 1, max(lo + 1, int(t_anchor * sr)))
    hi = min(n - 1, int((t_anchor + post_s) * sr))
    if hi - lo < 3:
        return t_anchor
    m = lo + int(np.argmin(env[lo : mid + 1]))
    p = m + int(np.argmax(env[m : hi + 1]))
    return _first_crossing(env, m, p, fraction) / sr


def attack_before(
    env: np.ndarray,
    db: np.ndarray,
    frame_s: float,
    sr: int,
    t: float,
    p: OnsetParams,
    gate: float,
) -> float:
    """Earliest attack of the attack band in [t - lookback, t], or t if there is none.

    A layered kick's top layer starts with a broadband click; its body enters the detection band
    later. The attack must rise by `attack_min_rise_db` within the rise window and be loud enough
    (`gate`), so the decaying tail of an earlier hit or a soft hat cannot pull the onset back.
    """
    lag = max(1, int(round(p.rise_window_ms / 1000 / frame_s)))
    lo = max(lag, int((t - p.attack_lookback_ms / 1000) / frame_s))
    hi = min(len(db) - 1, int(t / frame_s) + 1)
    if hi - lo < 2:
        return t
    peak_span = max(1, int(round(0.010 / frame_s)))
    for f in range(lo, hi + 1):
        rise = db[f] - db[f - lag : f].min()
        if rise < p.attack_min_rise_db:
            continue
        pk = f + int(np.argmax(db[f : min(len(db), f + peak_span)]))
        if db[pk] < gate:
            continue
        # Sample-accurate crossing between the valley before the rise and its peak.
        m_lo = max(0, int((f - lag) * frame_s * sr))
        p_hi = min(len(env) - 1, int((pk + 1) * frame_s * sr))
        if p_hi - m_lo < 3:
            return t
        p_s = m_lo + int(np.argmax(env[m_lo : p_hi + 1]))
        m_s = m_lo + int(np.argmin(env[m_lo : p_s + 1]))
        t_a = _first_crossing(env, m_s, p_s, p.refine_fraction) / sr
        return min(t, t_a)
    return t


def detect_onsets(x: np.ndarray, sr: int, p: OnsetParams) -> BandOnsets:
    env_d = envelope(bandpass(x, sr, *p.detect_band, order=p.detect_order), sr, p.detect_smooth_ms)
    db, frame_s = frame_levels_db(env_d, sr)
    if len(db) < 8:
        return BandOnsets(np.array([]), np.array([]), db, frame_s)

    lag = max(1, int(round(p.rise_window_ms / 1000 / frame_s)))
    post = max(1, int(round(0.015 / frame_s)))
    pre_min = sliding_window_view(np.concatenate([np.full(lag, db[0]), db]), lag)[: len(db)].min(1)
    post_max = sliding_window_view(np.concatenate([db, np.full(post, db[-1])]), post + 1)[
        : len(db)
    ].max(1)
    rise = db - pre_min

    distance = max(1, int(round(p.min_ioi_ms / 1000 / frame_s)))
    peaks, _ = find_peaks(rise, height=p.min_rise_db, distance=distance)
    gate = np.percentile(db, 99.5) + p.gate_db
    peaks = peaks[post_max[peaks] > gate]
    if len(peaks) == 0:
        return BandOnsets(np.array([]), np.array([]), db, frame_s)

    # Two-stage timing: the detection band (which only this instrument occupies) says where the
    # attack is; the wide refinement band (short filter ringing) pins it to a fraction of a ms.
    env_r = envelope(bandpass(x, sr, *p.refine_band), sr, p.refine_smooth_ms)
    coarse = peaks * frame_s
    anchors = [refine_onset(env_d, sr, t, p.refine_fraction) for t in coarse]
    times = np.array([refine_near(env_r, sr, t, p.refine_fraction) for t in anchors])
    if p.attack_band is not None:
        env_a = envelope(bandpass(x, sr, *p.attack_band), sr, p.attack_smooth_ms)
        db_a, frame_a = frame_levels_db(env_a, sr)
        gate_a = np.percentile(db_a, 99.5) + p.attack_gate_db
        # Rises are measured from a floor 20 dB under the gate: out of silence, filter pre-ring
        # would otherwise count as a 10 dB "rise" milliseconds before the real click.
        db_a = np.maximum(db_a, gate_a - 20.0)
        times = np.array([attack_before(env_a, db_a, frame_a, sr, t, p, gate_a) for t in times])
    levels = post_max[peaks]

    # Refinement can collapse two coarse peaks onto one attack: keep the louder.
    order = np.argsort(times)
    times, levels = times[order], levels[order]
    keep = np.ones(len(times), dtype=bool)
    min_gap = p.min_ioi_ms / 1000 * 0.5
    for i in range(1, len(times)):
        if times[i] - times[i - 1] < min_gap:
            loser = i if levels[i] < levels[i - 1] else i - 1
            keep[loser] = False
    return BandOnsets(times[keep], levels[keep], db, frame_s)
