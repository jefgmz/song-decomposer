"""SoundDNA: the measurable aesthetics of a mix (spectral balance, stereo image, sidechain, dynamics).

Product rule (PLAN §2): never guess brands or plugins. Every attribute here is a measurement with a
confidence, worded in producer language by the report layer.

Sidechain ("pumping") is the key tech house attribute and the hard one. A stem's level is low right
after the kick for two very different reasons:
- **ducking**: a sound that is sustaining when the kick hits drops in level *at* the kick and comes
  back smoothly with no new attack (compressor release or a volume-shaper curve);
- **arrangement**: the bass simply plays on the "&" (its previous note already ended), or a note is
  released at the kick and the next one starts later. The level is low on the kick and high on the
  "&", but there is no recovery between the kick and the next note's attack.
So the gain curve is measured only on kicks where the stem is already sounding just before the kick
and does not start a note with it, and only up to the stem's next note onset. A kick counts as ducked
when the level dips within the first ~35% of the beat *and* recovers without an onset. The same test
at off-beat control times (half a beat after each kick) tells kick-locked ducking from a stem that
just wobbles (tremolo, gated pads, a busy arrangement).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import BaseModel, Field
from scipy.ndimage import uniform_filter1d
from scipy.signal import resample_poly, welch

from decomposer import i18n
from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.pocket import BASS_PARAMS
from decomposer.analyzers.separation import Stems
from decomposer.audio import Audio
from decomposer.core.graph import AnalysisContext, Analyzer, AnalyzerConfig, register
from decomposer.core.measure import Measured, clamp01, confidence_tier, count_confidence
from decomposer.dsp.onsets import OnsetParams, bandpass, detect_onsets

BANDS: tuple[tuple[str, float, float], ...] = (
    ("sub", 20.0, 60.0),
    ("bass", 60.0, 250.0),
    ("low_mid", 250.0, 500.0),
    ("mid", 500.0, 2000.0),
    ("high_mid", 2000.0, 6000.0),
    ("air", 6000.0, 20000.0),
)
# Display names, (English, Spanish).
BAND_NAMES: dict[str, tuple[str, str]] = {
    "sub": ("sub", "sub"),
    "bass": ("lows", "graves"),
    "low_mid": ("low mids", "medios graves"),
    "mid": ("mids", "medios"),
    "high_mid": ("high mids", "medios agudos"),
    "air": ("presence / air", "presencia / aire"),
}
SIDECHAIN_STEMS = ("bass", "other", "vocals")
STEM_PHRASES: dict[str, tuple[str, str]] = {
    "bass": ("the bass", "el bajo"),
    "other": ("the pads / synths", "los pads / synths"),
    "vocals": ("the vocals", "las voces"),
    "drums": ("the drums", "la batería"),
}


def band_name(name: str) -> str:
    return i18n.pick(*BAND_NAMES[name])


def stem_phrase(stem: str) -> str:
    """ "the bass", or the stem's key when it has no phrase."""
    return i18n.pick(*STEM_PHRASES[stem]) if stem in STEM_PHRASES else stem


PLURAL_STEMS = {"other", "vocals"}
CURVE_POINTS = 32
FINE_POINTS = 128  # internal resolution of the gain curve (one beat)

# Envelope band per stem: keeps kick bleed (sub thump, click) out of the pads' envelope.
STEM_BANDS = {"bass": (30.0, 300.0), "other": (150.0, 5000.0), "vocals": (150.0, 5000.0)}
SYNTH_PARAMS = OnsetParams(
    detect_band=(150.0, 5000.0),
    refine_band=(150.0, 8000.0),
    # Chords beat (two saws a minor third apart modulate the level at 40-110 Hz): smooth over a
    # few beating periods and ask for a real attack, so a sustained pad is not read as a stream of
    # notes.
    detect_smooth_ms=12.0,
    refine_smooth_ms=3.0,
    rise_window_ms=20.0,
    min_rise_db=9.0,
    min_ioi_ms=60.0,
)


# ---------------------------------------------------------------- report


class SpectralBand(BaseModel):
    name: str
    lo_hz: float
    hi_hz: float
    db: float  # per-octave level relative to the mean of the six bands


class SpectralBalance(BaseModel):
    bands: list[SpectralBand]
    tilt_db_per_oct: float  # slope of the per-octave level, 50 Hz - 12.5 kHz (0 = pink noise)
    centroid_hz: float


class StereoBand(BaseModel):
    name: str
    lo_hz: float
    hi_hz: float
    width: float


class StereoImage(BaseModel):
    width: float  # 0 mono .. 1 fully decorrelated (1 - L/R correlation), mean of the bands > 250 Hz
    by_band: list[StereoBand]
    sub_mono: Measured[bool]
    correlation: float  # full-band L/R correlation, -1..1
    mono_file: bool = Field(default=False, exclude=True)  # L = R: nothing to say about the image


class SidechainStem(BaseModel):
    """Per-stem measurement (not serialised: the contract reports only the strongest stem)."""

    stem: str
    kicks_used: int
    ducked_share: float  # kicks whose stem level dips and recovers without a new note
    control_share: float  # same test half a beat after the kick
    depth_db: float | None
    release_ms: float | None
    curve: list[float] | None
    contrast_db: float  # median dip at the kick minus the same dip half a beat later
    fit_r2: float  # how well the dip fits a gain-recovery shape
    dip_start: float  # fraction of the beat where the median curve reaches half its depth
    detected: bool
    confidence: float


class Sidechain(BaseModel):
    detected: Measured[bool]
    depth_db: float | None
    release_ms: float | None
    target: str | None
    curve: list[float] | None
    per_stem: list[SidechainStem] = Field(default_factory=list, exclude=True)


class StemCrest(BaseModel):
    crest_db: float


class Dynamics(BaseModel):
    crest_db: float  # peak - RMS of the mix over its active (non-silent) part
    punch: float  # 0..1, transient-to-body ratio of the drum hits
    per_stem: dict[str, StemCrest]


class Attribute(BaseModel):
    key: str
    label: str
    value: str
    confidence: float


class SoundReport(BaseModel):
    spectral_balance: SpectralBalance
    stereo: StereoImage
    sidechain: Sidechain
    dynamics: Dynamics
    attributes: list[Attribute]
    summary: list[str]


class SoundConfig(AnalyzerConfig):
    nperseg: int = 16384
    sub_mono_hz: float = 120.0
    sub_mono_min_corr: float = 0.9
    # Sidechain
    env_window_ms: float = 25.0  # > one period of a 55 Hz bass, and of a chord's beating
    env_hop_s: float = 0.002
    silent_db: float = -80.0  # a stem whose loud part is under this (dBFS power) is empty
    active_db: float = 30.0  # a stem is "sounding" within this many dB of its p99 level
    # Reference level just before the kick, kept clear of the kick by half an envelope window.
    pre_s: tuple[float, float] = (0.025, 0.012)
    # A held sound is as loud just before the kick as it was a few tens of ms earlier. A note
    # released right before the kick (an off-beat bass line) is not, and has nothing to duck.
    fade_s: tuple[float, float] = (0.07, 0.035)
    fade_db: float = 3.0
    onset_guard_s: tuple[float, float] = (0.03, 0.04)  # a stem note this close to the kick: skip it
    dip_window: float = 0.35  # fraction of the beat where the dip must happen
    min_dip_db: float = 2.0
    min_fit_r2: float = 0.5  # the dip must look like a gain recovery (fit_duck)
    max_dip_start: float = 0.1  # ducking starts at the kick: half depth within 10 % of the beat
    min_kicks: int = 8
    min_depth_db: float = 2.0
    min_ducked_share: float = 0.35
    min_contrast_db: float = 2.0  # kick-locked dip minus the same dip half a beat later
    # Brightness (tilt, dB/oct): measured on the first tech house masters, see eval-notes 22.
    dark_tilt: float = -2.5
    bright_tilt: float = -0.5


@register
class SoundDNA(Analyzer):
    name = "sound"
    version = "0.1.0"
    requires = ("separation", "grid", "voices")
    optional = ("loudness",)
    config_model = SoundConfig
    localized = True  # attributes, notes and summary

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> SoundReport:
        return analyze_sound(
            ctx.audio,
            inputs["separation"],
            inputs["grid"],
            inputs["voices"],
            inputs.get("loudness"),
            self.config,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------- spectral balance & stereo


def _octaves(lo: float, hi: float) -> float:
    return float(np.log2(hi / lo))


def _band_power(f: np.ndarray, p: np.ndarray, lo: float, hi: float) -> float:
    m = (f >= lo) & (f < hi)
    return float(np.sum(p[m])) if m.any() else 0.0


def _is_mono(audio: Audio) -> bool:
    if audio.channels < 2:
        return True
    lr = audio.samples[:2]
    return float(np.max(np.abs(lr[0] - lr[1]))) <= 1e-5 * (float(np.max(np.abs(lr))) + 1e-12)


def spectral_balance(f: np.ndarray, p: np.ndarray) -> SpectralBalance:
    """p: power spectral density of the mix (sum of mid and side)."""
    per_oct = []
    for _, lo, hi in BANDS:
        hi_eff = min(hi, float(f[-1]))
        per_oct.append(_band_power(f, p, lo, hi_eff) / max(_octaves(lo, hi_eff), 1e-3))
    db = 10 * np.log10(np.array(per_oct) + 1e-20)
    db -= db.mean()
    bands = [
        SpectralBand(name=n, lo_hz=lo, hi_hz=hi, db=round(float(d), 2))
        for (n, lo, hi), d in zip(BANDS, db, strict=True)
    ]
    # Tilt: third-octave bands, per-octave normalised (pink noise is flat), least squares in log2 f.
    centres = 1000.0 * 2.0 ** (np.arange(-13, 11) / 3)  # 50 Hz .. 10 kHz
    levels = []
    for c in centres:
        lo, hi = c * 2 ** (-1 / 6), c * 2 ** (1 / 6)
        levels.append(10 * np.log10(_band_power(f, p, lo, hi) * 3 + 1e-20))
    slope = float(np.polyfit(np.log2(centres), np.array(levels), 1)[0])
    m = (f >= 20) & (f <= 20000)
    centroid = float(np.sum(f[m] * p[m]) / (np.sum(p[m]) + 1e-20))
    return SpectralBalance(
        bands=bands, tilt_db_per_oct=round(slope, 2), centroid_hz=round(centroid, 1)
    )


def stereo_image(
    f: np.ndarray, p_mid: np.ndarray, p_side: np.ndarray, audio: Audio, cfg: SoundConfig
) -> StereoImage:
    if _is_mono(audio):
        return StereoImage(
            width=0.0,
            by_band=[StereoBand(name=n, lo_hz=lo, hi_hz=hi, width=0.0) for n, lo, hi in BANDS],
            sub_mono=Measured(
                value=True,
                confidence=0.3,
                note=i18n.pick(
                    "mono file: no stereo information from the production",
                    "archivo mono: no hay información estéreo de la producción",
                ),
            ),
            correlation=1.0,
            mono_file=True,
        )

    def corr(lo: float, hi: float) -> float:
        m, s = _band_power(f, p_mid, lo, hi), _band_power(f, p_side, lo, hi)
        return (m - s) / (m + s) if m + s > 0 else 1.0

    by_band = []
    for n, lo, hi in BANDS:
        by_band.append(
            StereoBand(name=n, lo_hz=lo, hi_hz=hi, width=round(clamp01(1.0 - corr(lo, hi)), 3))
        )
    # Overall width: bands above 250 Hz (where the image is heard), leaving out bands with almost
    # no content (their side/mid ratio is noise).
    power = {n: _band_power(f, p_mid + p_side, lo, hi) / _octaves(lo, hi) for n, lo, hi in BANDS}
    loudest = max(power.values()) + 1e-20
    upper = [b.width for b in by_band if b.lo_hz >= 250.0 and power[b.name] > 1e-4 * loudest]
    width = float(np.mean(upper)) if upper else 0.0
    lr = audio.samples[:2].astype(np.float64)
    full = float(2 * np.sum(lr[0] * lr[1]) / (np.sum(lr[0] ** 2) + np.sum(lr[1] ** 2) + 1e-20))

    c_sub = corr(20.0, cfg.sub_mono_hz)
    sub_p = _band_power(f, p_mid + p_side, 20.0, cfg.sub_mono_hz)
    total = _band_power(f, p_mid + p_side, 20.0, 20000.0)
    present = clamp01((10 * np.log10(sub_p / (total + 1e-20) + 1e-20) + 40.0) / 20.0)
    margin = clamp01(abs(c_sub - cfg.sub_mono_min_corr) / 0.08)
    side_db = 10 * np.log10(
        _band_power(f, p_side, 20.0, cfg.sub_mono_hz)
        / (_band_power(f, p_mid, 20.0, cfg.sub_mono_hz) + 1e-20)
        + 1e-20
    )
    sub_mono = Measured(
        value=bool(c_sub >= cfg.sub_mono_min_corr),
        confidence=round(clamp01(present * (0.55 + 0.45 * margin)), 3),
        note=i18n.t(
            "L/R correlation below {hz:.0f} Hz {c:.2f}, side {side:.0f} dB",
            "correlación L/R bajo {hz:.0f} Hz {c:.2f}, side {side:.0f} dB",
            hz=cfg.sub_mono_hz,
            c=c_sub,
            side=side_db,
        ),
    )
    return StereoImage(
        width=round(width, 3),
        by_band=by_band,
        sub_mono=sub_mono,
        correlation=round(full, 3),
    )


# ---------------------------------------------------------------- sidechain


def envelope_db(
    x: np.ndarray, sr: int, band: tuple[float, float], cfg: SoundConfig
) -> tuple[np.ndarray, float]:
    """(short-time RMS level in dB, exact frame period in s): centred window (zero phase).

    The frame period is hop / sr, not the nominal env_hop_s (88 samples at 44.1 kHz = 1.9955 ms:
    finding 1).
    """
    y = bandpass(x, sr, *band)
    w = max(1, int(sr * cfg.env_window_ms / 1000))
    hop = max(1, int(round(sr * cfg.env_hop_s)))
    e = uniform_filter1d(y * y, w, mode="nearest")[::hop]
    return 10 * np.log10(e + 1e-14), hop / sr


def _gain_rows(
    e: np.ndarray,
    hop_s: float,
    times: np.ndarray,
    periods: np.ndarray,
    onsets: np.ndarray,
    stops: np.ndarray,
    floor: float,
    cfg: SoundConfig,
) -> np.ndarray:
    """One row per usable time: level (dB) relative to just before it over one beat, NaN after the
    stem's next note onset (or the next stop time)."""
    phis = np.arange(FINE_POINTS) / FINE_POINTS
    rows = []
    n = len(e)
    for t, T in zip(times, periods, strict=True):
        a, b = int((t - cfg.pre_s[0]) / hop_s), int((t - cfg.pre_s[1]) / hop_s)
        if a < 0 or int((t + T) / hop_s) >= n:
            continue
        pre = float(np.mean(e[a:b]))
        if pre < floor:
            continue  # the stem is not sounding when the kick hits: nothing to duck
        c, d = int((t - cfg.fade_s[0]) / hop_s), int((t - cfg.fade_s[1]) / hop_s)
        if c >= 0 and pre < float(np.max(e[c:d])) - cfg.fade_db:
            continue  # a note fading out (its release) right before the kick, not a held sound
        j = np.searchsorted(onsets, t - cfg.onset_guard_s[0])
        if j < len(onsets) and onsets[j] <= t + cfg.onset_guard_s[1]:
            continue  # a note starts with the kick: its attack hides any ducking
        end = t + T
        if j < len(onsets):
            end = min(end, onsets[j])
        k = np.searchsorted(stops, t + 0.5 * T * 0.1, side="right")
        if k < len(stops):
            end = min(end, stops[k])
        # The centred envelope sees a new attack half a window early.
        end -= 0.5 * cfg.env_window_ms / 1000 + 0.01
        ts = t + phis * T
        g = e[np.minimum((ts / hop_s).astype(int), n - 1)] - pre
        g[ts > end] = np.nan
        rows.append(g)
    return np.array(rows) if rows else np.empty((0, FINE_POINTS))


def _ducked(rows: np.ndarray, cfg: SoundConfig) -> np.ndarray:
    """Per row: dips within the dip window and comes back without a new note."""
    if len(rows) == 0:
        return np.zeros(0, dtype=bool)
    win = int(cfg.dip_window * FINE_POINTS)
    out = np.zeros(len(rows), dtype=bool)
    for i, g in enumerate(rows):
        head = g[:win]
        if np.all(np.isnan(head)):
            continue
        k = int(np.nanargmin(head))
        d = float(head[k])
        tail = g[k:]
        if d > -cfg.min_dip_db or np.all(np.isnan(tail)):
            continue
        rec = float(np.nanmax(tail)) - d
        out[i] = rec >= max(1.5, 0.5 * abs(d))
    return out


def _curve_stats(
    rows: np.ndarray, period_s: float, dip_window: float
) -> tuple[np.ndarray, np.ndarray, float, float | None, float]:
    """(median gain curve over one beat, mask of the points measured on enough kicks, depth dB,
    release ms to 90 % recovery or None, dip onset as a fraction of the beat: where the curve first
    reaches half the depth)."""
    valid = np.sum(~np.isnan(rows), axis=0)
    enough = valid >= max(3, 0.3 * len(rows))
    med = np.full(rows.shape[1], np.nan)
    if enough.any():
        med[enough] = np.nanmedian(rows[:, enough], axis=0)
    # Hold the last measured value (the stem's next note cuts most rows before the next kick).
    for i in range(1, len(med)):
        if np.isnan(med[i]):
            med[i] = med[i - 1]
    if np.isnan(med[0]):
        return np.zeros(rows.shape[1]), enough, 0.0, None, 1.0
    win = int(dip_window * FINE_POINTS)
    k = int(np.argmin(med[:win]))
    depth = float(med[k])
    start = int(np.argmax(med[: k + 1] <= 0.5 * depth)) / FINE_POINTS if depth < 0 else 1.0
    release = None
    target = 0.1 * depth
    after = np.flatnonzero(med[k:] >= target)
    measured_until = int(np.max(np.flatnonzero(enough), initial=0))
    if len(after) and k + after[0] <= measured_until and after[0] > 0:
        i = k + int(after[0])
        # Linear interpolation between the two points around the crossing.
        y0, y1 = med[i - 1], med[i]
        frac = (target - y0) / (y1 - y0) if y1 != y0 else 0.0
        release = (i - 1 + float(np.clip(frac, 0, 1))) / FINE_POINTS * period_s * 1000
    return med, enough, depth, release, start


DUCK_ATTACK_S = 0.002
FIT_DEPTHS = -np.arange(1.0, 30.25, 0.25)
FIT_RELEASES_MS = np.arange(20.0, 610.0, 10.0)


def fit_duck(
    curve: np.ndarray, valid: np.ndarray, period_s: float, hop_s: float, cfg: SoundConfig
) -> tuple[float, float, float]:
    """Fit a sidechain gain model to a measured median curve: (depth dB, release ms, R²).

    Model: the gain falls to `depth` in 2 ms at the kick and recovers exponentially in dB, reaching
    90 % at `release` (the usual meaning of a compressor's release for a producer). It is smoothed
    by the same envelope window as the measurement, so the window's smearing (which makes a raw
    curve read ~25 % shallow) is not mistaken for the sound. R² says whether the dip has the
    shape of a gain recovery at all: a gap between notes is a step, not an exponential.
    """
    if valid.sum() < 6:
        return 0.0, 0.0, 0.0
    w = max(1, int(round(cfg.env_window_ms / 1000 / hop_s)))
    pre = int(round(cfg.pre_s[0] / hop_s)) + w
    t = (np.arange(pre + int(period_s / hop_s) + w) - pre) * hop_s
    since = np.maximum(t - DUCK_ATTACK_S, 0.0)
    tau = (FIT_RELEASES_MS / 1000 - DUCK_ATTACK_S) / np.log(10.0)
    shape = np.where(t < 0, 0.0, np.where(t < DUCK_ATTACK_S, t / DUCK_ATTACK_S, 1.0))
    rec = np.exp(-since[None, :] / tau[:, None]) * shape[None, :]  # (n_rel, n_t), 0 before the kick
    g_db = FIT_DEPTHS[:, None, None] * rec[None, :, :]
    p = 10 ** (g_db / 10)
    c = np.cumsum(np.concatenate([np.zeros(p.shape[:2] + (1,)), p], axis=2), axis=2)
    half = w // 2
    lo = np.clip(np.arange(p.shape[2]) - half, 0, p.shape[2])
    hi = np.clip(np.arange(p.shape[2]) - half + w, 0, p.shape[2])
    sm = 10 * np.log10((c[..., hi] - c[..., lo]) / np.maximum(hi - lo, 1))
    a, b = pre - int(round(cfg.pre_s[0] / hop_s)), pre - int(round(cfg.pre_s[1] / hop_s))
    sm -= sm[..., a:b].mean(axis=2, keepdims=True)
    ts = np.arange(len(curve)) / len(curve) * period_s
    idx = np.clip(np.rint(ts / hop_s).astype(int) + pre, 0, sm.shape[2] - 1)
    model = sm[..., idx][..., valid]
    y = curve[valid]
    sse = np.sum((model - y) ** 2, axis=2)
    i, j = np.unravel_index(int(np.argmin(sse)), sse.shape)
    sst = float(np.sum((y - y.mean()) ** 2)) + 1e-9
    r2 = 1.0 - float(sse[i, j]) / sst
    return float(FIT_DEPTHS[i]), float(FIT_RELEASES_MS[j]), r2


def _guard_onsets(x: np.ndarray, sr: int, params: OnsetParams) -> np.ndarray:
    """Note onsets of a stem, only used to decide which kicks (and which part of the beat) to use.

    Run at 11 kHz: a guard needs ~5 ms precision, not the sub-millisecond timing of the drum
    analyzers, and this is the slow part of SoundDNA (three full-length stems).
    """
    ds = max(1, sr // 11025)
    if ds > 1:
        x = resample_poly(x, 1, ds)
    return np.sort(detect_onsets(x, sr // ds, params).times)


def _dip(
    rows: np.ndarray, period_s: float, hop_s: float, cfg: SoundConfig
) -> tuple[np.ndarray, float, float | None, float, float, float, float]:
    """(median curve, raw depth, raw release, dip start, fitted depth, fitted release, fit R²)."""
    med, enough, d, rel, start = _curve_stats(rows, period_s, cfg.dip_window)
    # Fit only the dip and its recovery: what follows is the arrangement (notes ending).
    k_min = int(np.argmin(med[: int(cfg.dip_window * FINE_POINTS)]))
    stop = int(0.75 * FINE_POINTS)
    k_peak = k_min + int(np.argmax(med[k_min:stop])) if stop > k_min else k_min
    fit_mask = enough.copy()
    fit_mask[k_peak + 3 :] = False
    fd, frel, r2 = fit_duck(med, fit_mask, period_s, hop_s, cfg)
    return med, d, rel, start, fd, frel, r2


def measure_sidechain(stems: Stems, grid: Grid, kicks: np.ndarray, cfg: SoundConfig) -> Sidechain:
    per_stem: list[SidechainStem] = []
    kicks = np.sort(np.asarray(kicks, dtype=float))
    if len(kicks) >= 2:
        _, _, periods = grid.locate(kicks)
    else:
        periods = np.array([])
    period_s = float(np.median(periods)) if len(periods) else 60.0 / grid.bpm
    for name in SIDECHAIN_STEMS:
        stem = stems.get(name)
        if stem is None or len(kicks) < 2:
            continue
        x = stem.mono()
        e, hop_s = envelope_db(x, stem.sr, STEM_BANDS[name], cfg)
        if float(np.percentile(e, 99)) < cfg.silent_db:
            continue  # an empty stem (HPSS / synthetic scenes without that part)
        floor = float(np.percentile(e, 99)) - cfg.active_db
        onsets = _guard_onsets(x, stem.sr, BASS_PARAMS if name == "bass" else SYNTH_PARAMS)
        rows = _gain_rows(e, hop_s, kicks, periods, onsets, kicks, floor, cfg)
        ducked = _ducked(rows, cfg)
        # Controls: half a beat after each kick, if no kick sits there (off-beat).
        ctrl = kicks + 0.5 * periods
        near = np.min(np.abs(ctrl[:, None] - kicks[None, :]), axis=1) < 0.15 * periods
        c_rows = _gain_rows(e, hop_s, ctrl[~near], periods[~near], onsets, kicks, floor, cfg)
        c_ducked = _ducked(c_rows, cfg)
        n = len(rows)
        share = float(np.mean(ducked)) if n else 0.0
        c_share = float(np.mean(c_ducked)) if len(c_rows) else 0.0
        depth, release, curve, start, r2, contrast = None, None, None, 1.0, 0.0, 0.0
        if n >= 3:
            # The curve is the median over every usable kick, ducked or not: an honest average.
            med, d, rel, start, fd, frel, r2 = _dip(rows, period_s, hop_s, cfg)
            curve = [round(float(v), 2) for v in med[:: FINE_POINTS // CURVE_POINTS]]
            if r2 >= cfg.min_fit_r2 and fd < 0:
                d, rel = fd, (frel if frel < 0.95 * period_s * 1000 else None)
            # Kick-locked contrast: the same fitted dip half a beat later. A tremolo or a gate
            # dips there too; the arrangement (notes ending) does not fit a recovery at all.
            c_depth = 0.0
            if len(c_rows) >= 3:
                _, _, _, _, cfd, _, cr2 = _dip(c_rows, period_s, hop_s, cfg)
                c_depth = cfd if cr2 >= cfg.min_fit_r2 else 0.0
            contrast = c_depth - d if r2 >= cfg.min_fit_r2 else 0.0
            depth = round(d, 2)
            release = round(rel, 1) if rel is not None else None
        detected = bool(
            n >= cfg.min_kicks
            and depth is not None
            and depth <= -cfg.min_depth_db
            and r2 >= cfg.min_fit_r2
            and start <= cfg.max_dip_start
            and share >= cfg.min_ducked_share
            and contrast >= cfg.min_contrast_db
        )
        support = count_confidence(n, 16)
        if detected:
            conf = (
                support
                * clamp01(contrast / 4.0)
                * clamp01(0.5 + (share - c_share))
                * clamp01((-(depth or 0.0) - 1.0) / 3.0)
                * clamp01((r2 - 0.3) / 0.5)
            )
        else:
            # Evidence of absence: held sound over the kicks and no kick-locked dip. Capped at
            # "medium": on separated stems a missed pump is likelier than a wrong one.
            conf = support * clamp01(1.0 - max(contrast, 0.0) / (2 * cfg.min_contrast_db)) * 0.65
        per_stem.append(
            SidechainStem(
                stem=name,
                kicks_used=n,
                ducked_share=round(share, 3),
                control_share=round(c_share, 3),
                depth_db=depth,
                release_ms=release,
                curve=curve,
                contrast_db=round(contrast, 2),
                fit_r2=round(r2, 3),
                dip_start=round(start, 3),
                detected=detected,
                confidence=round(clamp01(conf * stems.quality), 3),
            )
        )
    hits = [s for s in per_stem if s.detected]
    if hits:
        best = max(hits, key=lambda s: s.confidence * -(s.depth_db or 0.0))
        return Sidechain(
            detected=Measured(value=True, confidence=best.confidence),
            depth_db=best.depth_db,
            release_ms=best.release_ms,
            target=best.stem,
            curve=best.curve,
            per_stem=per_stem,
        )
    conf = max((s.confidence for s in per_stem), default=0.0)
    return Sidechain(
        detected=Measured(
            value=False,
            confidence=round(conf, 3),
            note=None
            if per_stem
            else i18n.pick(
                "no harmonic stems or no kick: it cannot be measured",
                "sin stems armónicos o sin kick: no se puede medir",
            ),
        ),
        depth_db=None,
        release_ms=None,
        target=None,
        curve=None,
        per_stem=per_stem,
    )


# ---------------------------------------------------------------- dynamics


def active_crest_db(x: np.ndarray, sr: int, block_s: float = 0.4, gate_db: float = 20.0) -> float:
    """Peak - RMS over the blocks within gate_db of the loud blocks (silent intros/breaks excluded)."""
    n = max(1, int(block_s * sr))
    m = len(x) // n
    if m == 0:
        return 0.0
    blocks = x[: m * n].reshape(m, n)
    ms = np.mean(blocks**2, axis=1)
    db = 10 * np.log10(ms + 1e-20)
    keep = db >= np.percentile(db, 95) - gate_db
    rms = np.sqrt(np.mean(ms[keep]))
    peak = float(np.max(np.abs(blocks[keep])))
    return float(20 * np.log10((peak + 1e-12) / (rms + 1e-12)))


def punch(x: np.ndarray, sr: int, hits: np.ndarray) -> tuple[float, float]:
    """(0..1 punch, median transient-to-body ratio in dB) of the drum stem at its kick/snare hits.

    Transient: RMS over the first 10 ms of the hit. Body: RMS over 30-120 ms. A clicky kit with
    short tails reads +5..+10 dB; modern tech house kicks, whose sub body is as loud as the click
    and lasts 200+ ms, read -5..+1 dB (eval-notes 22). Uncalibrated against listeners: the report
    words it as "attack vs body", not as a verdict.
    """
    ratios = []
    for t in hits:
        a = int(t * sr)
        if a < 0 or a + int(0.12 * sr) >= len(x):
            continue
        tr = x[a : a + int(0.01 * sr)]
        body = x[a + int(0.03 * sr) : a + int(0.12 * sr)]
        r = 10 * np.log10((np.mean(tr**2) + 1e-20) / (np.mean(body**2) + 1e-20))
        ratios.append(r)
    if not ratios:
        return 0.0, 0.0
    med = float(np.median(ratios))
    return clamp01((med + 6.0) / 14.0), med


# ---------------------------------------------------------------- analyzer


def analyze_sound(
    audio: Audio,
    stems: Stems,
    grid: Grid,
    hits: DrumHits,
    loudness: Any = None,
    cfg: SoundConfig | None = None,
) -> SoundReport:
    cfg = cfg or SoundConfig()
    sr = audio.sr
    if audio.channels >= 2:
        left, right = audio.samples[0], audio.samples[1]
    else:
        left = right = audio.samples[0]
    nper = min(cfg.nperseg, max(256, audio.n_samples // 4))
    f, p_mid = welch(0.5 * (left + right), sr, nperseg=nper)
    _, p_side = welch(0.5 * (left - right), sr, nperseg=nper)

    balance = spectral_balance(f, p_mid + p_side)
    stereo = stereo_image(f, p_mid, p_side, audio, cfg)
    kicks = hits.get("kick").times
    sidechain = measure_sidechain(stems, grid, kicks, cfg)

    mix = audio.mono()
    per_stem = {
        name: StemCrest(crest_db=round(active_crest_db(s.mono(), s.sr), 2))
        for name, s in stems.stems.items()
    }
    drums = stems.get("drums")
    pch, ratio_db = 0.0, 0.0
    if drums is not None:
        drum_hits = np.sort(np.concatenate([kicks, hits.get("snare").times]))
        pch, ratio_db = punch(drums.mono(), drums.sr, drum_hits)
    dynamics = Dynamics(
        crest_db=round(active_crest_db(mix, sr), 2), punch=round(pch, 3), per_stem=per_stem
    )
    attributes = _attributes(balance, stereo, sidechain, dynamics, loudness, hits, cfg, ratio_db)
    summary = _summary(balance, stereo, sidechain, dynamics, loudness, cfg)
    return SoundReport(
        spectral_balance=balance,
        stereo=stereo,
        sidechain=sidechain,
        dynamics=dynamics,
        attributes=attributes,
        summary=summary,
    )


# ---------------------------------------------------------------- wording


def brightness_key(tilt: float, cfg: SoundConfig) -> str:
    if tilt <= cfg.dark_tilt:
        return "dark"
    if tilt >= cfg.bright_tilt:
        return "bright"
    return "balanced"


BRIGHTNESS_WORDS = {
    "dark": ("dark", "oscuro"),
    "bright": ("bright", "brillante"),
    "balanced": ("balanced", "balanceado"),
}


def brightness(tilt: float, cfg: SoundConfig) -> str:
    return i18n.pick(*BRIGHTNESS_WORDS[brightness_key(tilt, cfg)])


def width_key(w: float) -> str:
    if w < 0.1:
        return "near_mono"
    if w < 0.3:
        return "narrow"
    if w < 0.55:
        return "moderate"
    return "wide"


# English, Spanish for a width (masculine: "ancho") and Spanish for an image (feminine: "imagen").
WIDTH_WORDS = {
    "near_mono": ("near mono", "casi mono", "casi mono"),
    "narrow": ("narrow", "estrecho", "estrecha"),
    "moderate": ("moderate", "moderado", "moderada"),
    "wide": ("wide", "amplio", "amplia"),
}


def width_word(w: float) -> str:
    en, es, _ = WIDTH_WORDS[width_key(w)]
    return i18n.pick(en, es)


def image_word(w: float) -> str:
    en, _, es = WIDTH_WORDS[width_key(w)]
    return i18n.pick(en, es)


def pump_word(depth: float) -> str:
    d = abs(depth)
    if d >= 6:
        return i18n.pick("strong pump", "bombeo marcado")
    if d >= 3:
        return i18n.pick("moderate pump", "bombeo moderado")
    return i18n.pick("subtle pump", "bombeo sutil")


def punch_word(p: float) -> str:
    if p >= 0.55:
        return i18n.pick("strong", "fuerte")
    if p >= 0.3:
        return i18n.pick("medium", "media")
    return i18n.pick("soft", "suave")


def loudness_word(lufs: float) -> str:
    if lufs >= -8:
        return i18n.pick("very loud (aggressive club master)", "muy alto (master de club agresivo)")
    if lufs >= -11:
        return i18n.pick("loud", "alto")
    if lufs >= -14:
        return i18n.pick("moderate (streaming level)", "moderado (nivel de streaming)")
    return i18n.pick("dynamic", "dinámico")


def _sidechain_text(sc: Sidechain) -> str:
    parts = [pump_word(sc.depth_db or 0.0), f"{sc.depth_db:.0f} dB".replace("-", "−")]
    if sc.release_ms is not None:
        parts.append(f"{sc.release_ms:.0f} ms")
    return ", ".join(parts)


def _attributes(
    balance: SpectralBalance,
    stereo: StereoImage,
    sc: Sidechain,
    dyn: Dynamics,
    loudness: Any,
    hits: DrumHits,
    cfg: SoundConfig,
    ratio_db: float,
) -> list[Attribute]:
    out = [
        Attribute(
            key="sub_mono",
            label=i18n.pick("Mono sub", "Sub en mono"),
            value=i18n.pick("yes", "sí") if stereo.sub_mono.value else "no",
            confidence=stereo.sub_mono.confidence,
        )
    ]
    if sc.detected.value:
        out.append(
            Attribute(
                key="sidechain",
                label="Sidechain",
                value=_sidechain_text(sc),
                confidence=sc.detected.confidence,
            )
        )
    else:
        out.append(
            Attribute(
                key="sidechain",
                label="Sidechain",
                value=i18n.pick("not detected", "no detectado"),
                confidence=sc.detected.confidence,
            )
        )
    # Brightness: the tilt is a robust long-term measure; confidence drops near the thresholds.
    tilt = balance.tilt_db_per_oct
    edge = min(abs(tilt - cfg.dark_tilt), abs(tilt - cfg.bright_tilt))
    out.append(
        Attribute(
            key="brillo",
            label=i18n.pick("Brightness", "Brillo"),
            value=brightness(tilt, cfg),
            confidence=round(clamp01(0.6 + edge / 1.5), 3),
        )
    )
    mono_file = stereo.mono_file
    out.append(
        Attribute(
            key="ancho",
            label=i18n.pick("Stereo width", "Ancho estéreo"),
            value=i18n.pick("mono (mono file)", "mono (archivo mono)")
            if mono_file
            else width_word(stereo.width),
            confidence=0.9 if not mono_file else 1.0,
        )
    )
    n_hits = len(hits.get("kick")) + len(hits.get("snare"))
    out.append(
        Attribute(
            key="pegada",
            label=i18n.pick("Punch", "Pegada"),
            value=i18n.t(
                "{word} (attack {db:+d} dB over the body)",
                "{word} (ataque {db:+d} dB respecto del cuerpo)",
                word=punch_word(dyn.punch),
                db=round(ratio_db),
            ).replace("-", "−"),
            # Uncalibrated scale: never stated with high confidence.
            confidence=round(clamp01(0.7 * hits.quality * count_confidence(n_hits, 32)), 3),
        )
    )
    if loudness is not None:
        lufs = float(loudness.integrated_lufs.value)
        out.append(
            Attribute(
                key="loudness",
                label="Loudness",
                value=f"{lufs:.1f} LUFS, {loudness_word(lufs)}".replace("-", "−"),
                confidence=float(loudness.integrated_lufs.confidence),
            )
        )
    out.append(
        Attribute(
            key="dinamica",
            label=i18n.pick("Dynamics", "Dinámica"),
            value=f"crest {dyn.crest_db:.1f} dB"
            + (
                i18n.pick(" (heavily compressed)", " (muy comprimido)")
                if dyn.crest_db < 9
                else i18n.pick(" (compressed)", " (comprimido)")
                if dyn.crest_db < 12
                else ""
            ),
            confidence=0.9,
        )
    )
    return out


def _hedged(conf: float, text: str) -> str | None:
    tier = confidence_tier(conf)
    if tier == "high":
        return text
    if tier == "medium":
        return i18n.pick("Probably ", "Probablemente ") + f"{text[0].lower()}{text[1:]}"
    return None


def _summary(
    balance: SpectralBalance,
    stereo: StereoImage,
    sc: Sidechain,
    dyn: Dynamics,
    loudness: Any,
    cfg: SoundConfig,
) -> list[str]:
    out: list[str] = []
    # Sidechain first: it defines the feel of a club track.
    if sc.detected.value and sc.depth_db is not None:
        others = [
            s for s in sc.per_stem if s.detected and s.stem != sc.target and s.depth_db is not None
        ]
        who = stem_phrase(sc.target or "")
        if others:
            sep = i18n.pick(" and ", " y ")
            who += sep + sep.join(stem_phrase(s.stem) for s in others)
        plural = bool(others) or sc.target in PLURAL_STEMS
        verb = i18n.pick("pump", "bombean") if plural else i18n.pick("pumps", "bombea")
        rel = (
            i18n.t(" with a ~{ms:.0f} ms release", " con release de ~{ms:.0f} ms", ms=sc.release_ms)
            if sc.release_ms is not None
            else ""
        )
        style = (
            i18n.pick(", typical of tech house / house", ", típico de tech house / house")
            if abs(sc.depth_db) >= 4 and (sc.release_ms or 0) <= 250
            else ""
        )
        s = _hedged(
            sc.detected.confidence,
            i18n.t(
                "{who} {verb} with the kick: ~{db:.0f} dB of sidechain{rel}{style}",
                "{who} {verb} con el kick: sidechain de ~{db:.0f} dB{rel}{style}",
                who=f"{who[0].upper()}{who[1:]}",
                verb=verb,
                db=sc.depth_db,
                rel=rel,
                style=style,
            ).replace("-", "−"),
        )
        if s:
            out.append(s)
    elif not sc.detected.value and sc.detected.tier != "low":
        out.append(
            i18n.pick(
                "Probably no marked sidechain: the stems that sustain over the kick do not drop in "
                "level with it (a gentle pump, or one only in some sections, can slip through).",
                "Probablemente sin sidechain marcado: los stems que suenan sostenidos sobre el kick no "
                "bajan de nivel con él (un bombeo suave o solo en algunas secciones puede escaparse).",
            )
        )
    sm = stereo.sub_mono
    if stereo.mono_file:
        out.append(
            i18n.pick(
                "The file is mono: the stereo image cannot be measured.",
                "El archivo es mono: no se puede medir la imagen estéreo.",
            )
        )
    else:
        if sm.value:
            s = _hedged(
                sm.confidence,
                i18n.pick(
                    "The sub is mono (everything under 120 Hz sits in the centre), as the club "
                    "asks for",
                    "Sub en mono (lo de abajo de 120 Hz suena centrado), como pide el club",
                ),
            )
        else:
            s = _hedged(
                sm.confidence,
                i18n.pick(
                    "The sub carries stereo information (under 120 Hz is not mono): it can lose "
                    "punch on a club system",
                    "El sub tiene información estéreo (abajo de 120 Hz no está en mono): "
                    "puede perder pegada en un sistema de club",
                ),
            )
        if s:
            out.append(s)
        wide = max(stereo.by_band, key=lambda b: b.width)
        out.append(
            i18n.t(
                "Stereo image: {word} (width {w:.2f}); the widest band is the {band} ({bw:.2f}).",
                "Imagen estéreo {word} (ancho {w:.2f}); lo más abierto está en {band} ({bw:.2f}).",
                word=image_word(stereo.width),
                w=stereo.width,
                band=band_name(wide.name),
                bw=wide.width,
            )
        )
    loud = max(balance.bands, key=lambda b: b.db)
    word = brightness(balance.tilt_db_per_oct, cfg)
    if brightness_key(balance.tilt_db_per_oct, cfg) == "balanced":
        mid = 0.5 * (cfg.dark_tilt + cfg.bright_tilt)
        span = 0.5 * (cfg.bright_tilt - cfg.dark_tilt)
        lean = (balance.tilt_db_per_oct - mid) / span
        if lean <= -0.5:
            word += i18n.pick(", leaning dark", ", tirando a oscuro")
        elif lean >= 0.5:
            word += i18n.pick(", leaning bright", ", tirando a brillante")
    out.append(
        i18n.t(
            "Tonal balance: {word} (tilt {tilt:+.1f} dB/oct); the heaviest band: {band} "
            "({db:+.1f} dB over the mean).",
            "Balance tonal {word} (pendiente {tilt:+.1f} dB/oct); la banda que más pesa: {band} "
            "({db:+.1f} dB sobre la media).",
            word=word,
            tilt=balance.tilt_db_per_oct,
            band=band_name(loud.name),
            db=loud.db,
        ).replace("-", "−")
    )
    dyn_txt = i18n.t(
        "Dynamics: crest {crest:.1f} dB, punch {punch} ({p:.2f})",
        "Dinámica: crest {crest:.1f} dB, pegada {punch} ({p:.2f})",
        crest=dyn.crest_db,
        punch=punch_word(dyn.punch),
        p=dyn.punch,
    )
    if loudness is not None:
        lufs = float(loudness.integrated_lufs.value)
        dyn_txt += f", {lufs:.1f} LUFS: {loudness_word(lufs)}".replace("-", "−")
    out.append(dyn_txt + ".")
    return out


def _dots(c: float) -> str:
    return "●●●" if c >= 0.8 else "●●○" if c >= 0.5 else "●○○"


def render_markdown_sound(r: SoundReport) -> list[str]:
    out = [i18n.pick("## Sound aesthetics", "## Estética de sonido"), ""]
    out += [f"- {s}" for s in r.summary]
    head = i18n.pick("| Attribute | Value | Confidence |", "| Atributo | Valor | Confianza |")
    out += ["", head, "|---|---|---|"]
    for a in r.attributes:
        out.append(f"| {a.label} | {a.value} | {_dots(a.confidence)} |")
    head = i18n.pick(
        "| Band | Range | Level (dB/oct, rel.) | Stereo width |",
        "| Banda | Rango | Nivel (dB/oct, rel.) | Ancho estéreo |",
    )
    out += ["", head, "|---|---|---|---|"]
    widths = {b.name: b.width for b in r.stereo.by_band}
    for b in r.spectral_balance.bands:
        out.append(
            f"| {band_name(b.name)} | {b.lo_hz:.0f}–{b.hi_hz:.0f} Hz | {b.db:+.1f} | "
            f"{widths.get(b.name, 0.0):.2f} |"
        )
    sc = r.sidechain
    if sc.per_stem:
        out += [
            "",
            i18n.pick(
                "Sidechain per stem (kicks measured · ducked · offbeat control · depth · release):",
                "Sidechain por stem (kicks medidos · con bombeo · control a contratiempo · "
                "profundidad · release):",
            ),
            "",
        ]
        for s in sc.per_stem:
            # Depth and release only mean something when the dip has the shape of a gain recovery.
            shaped = s.depth_db is not None and s.fit_r2 >= 0.5
            depth = f"{s.depth_db:+.1f} dB".replace("-", "−") if shaped else "—"
            rel = f"{s.release_ms:.0f} ms" if shaped and s.release_ms is not None else "—"
            mark = i18n.pick("**yes**", "**sí**") if s.detected else "no"
            out.append(
                f"- {stem_phrase(s.stem)}: {mark} · {s.kicks_used} · {s.ducked_share:.0%} · "
                f"{s.control_share:.0%} · {depth} · {rel}"
            )
    out.append("")
    return out
