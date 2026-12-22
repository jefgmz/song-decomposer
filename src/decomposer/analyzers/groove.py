"""GrooveDNA: feel, swing, per-instrument placement, humanisation, accents and a reusable template."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.core.graph import AnalysisContext, Analyzer, AnalyzerConfig, register
from decomposer.core.measure import Measured, clamp01, count_confidence, robust_sigma, within
from decomposer.rhythm import (
    BINARY_LABELS,
    TERNARY_LABELS,
    AssignedHits,
    assign_all,
    feel_residuals,
)

Feel = Literal["binary", "ternary"]
TimingStyle = Literal["quantized", "lightly_humanized", "human"]
Placement = Literal["laid_back", "on_grid", "ahead"]


class PositionStat(BaseModel):
    step: int
    label: str
    count: int
    offset_ms: float
    jitter_ms: float
    velocity: float


class InstrumentGroove(BaseModel):
    instrument: str
    hits: int
    offset_ms: Measured[float]  # count-weighted mean of per-position medians, relative to the kick
    placement: Placement
    jitter_ms: float
    positions: list[PositionStat]
    ghost_notes: int | None = None
    swing_16: Measured[float] | None = None  # its own: a shaker often swings more than the hats


class GrooveTemplate(BaseModel):
    """One bar of timing + velocity per step: tempo-independent (offsets are in beats)."""

    steps_per_beat: int
    beats_per_bar: int
    offsets_beats: list[float]
    velocities: list[float]
    has_data: list[bool]
    reference_bpm: float


class GrooveReport(BaseModel):
    feel: Measured[str]
    swing_16: Measured[float] | None
    swing_8: Measured[float] | None
    swing_source: str | None
    humanization_ms: Measured[float]
    timing_style: Measured[str]
    instruments: list[InstrumentGroove]
    relative_offsets_ms: dict[str, Measured[float]]
    accent_profile: dict[str, list[float]]
    template: GrooveTemplate


class GrooveConfig(AnalyzerConfig):
    detector_noise_ms: float = (
        1.0  # timing noise floor of the detector (from eval), removed in quadrature
    )
    placement_threshold_ms: float = 6.0
    quantized_max_ms: float = 2.5
    light_human_max_ms: float = 7.0
    ghost_db_below_backbeat: float = 12.0
    min_group: int = 4


def _systematic(
    a: AssignedHits, sub: int, min_group: int
) -> tuple[np.ndarray, list[PositionStat], str]:
    """Residuals around each position's median, and per-position stats."""
    labels = BINARY_LABELS if sub == 4 else TERNARY_LABELS
    resid: list[np.ndarray] = []
    stats: list[PositionStat] = []
    for k in range(sub):
        sel = a.step == k
        n = int(sel.sum())
        if n == 0:
            continue
        off = a.offset_ms[sel]
        med = float(np.median(off))
        jit = robust_sigma(off) if n >= 2 else 0.0
        if n >= min_group:
            resid.append(off - med)
        stats.append(
            PositionStat(
                step=k,
                label=labels[k],
                count=n,
                offset_ms=round(med, 2),
                jitter_ms=round(jit, 2),
                velocity=round(float(a.velocity[sel].mean()), 3),
            )
        )
    return (np.concatenate(resid) if resid else np.array([])), stats, ""


SWING_TOLERANCE = 2.0  # points: under this nobody hears a different swing
PLACEMENT_TOLERANCE_MS = 5.0


def _swing(
    assigned: dict[str, AssignedHits], sub: int
) -> tuple[float | None, float | None, str | None, float, float]:
    """Swing percentages (MPC definition, 50 = straight) from the best-populated instrument, and how likely
    each is to be right within SWING_TOLERANCE."""

    def med(a: AssignedHits, steps: tuple[int, ...]) -> tuple[float | None, int]:
        sel = np.isin(a.step, steps)
        return (float(np.median(a.delta_beats[sel])) if sel.sum() else None), int(sel.sum())

    if sub == 4:
        off16, off8 = (1, 3), (2,)
    else:
        off16, off8 = (), (2,)

    # Kit first, then percussion: the kit carries the groove and is detected more reliably; a perc
    # loop decides the swing only when the kit has too few off-beat hits (a hat-less top loop).
    ranked = sorted(
        assigned.items(),
        key=lambda kv: (kv[0] not in KIT, -int(np.isin(kv[1].step, off16 + off8).sum())),
    )
    for inst, a in ranked:
        on, n_on = med(a, (0,))
        d16, n16 = med(a, off16) if off16 else (None, 0)
        d8, n8 = med(a, off8)
        if n16 + n8 < 8:
            continue
        on = on if on is not None and n_on >= 4 else 0.0
        s16 = 50.0 + 200.0 * (d16 - on) if d16 is not None and n16 >= 8 else None
        if sub == 4:
            s8 = 50.0 + 100.0 * (d8 - on) if d8 is not None and n8 >= 8 else None
        else:
            s8 = 100.0 * (2.0 / 3.0 + d8 - on) if d8 is not None and n8 >= 8 else None

        def sure(steps: tuple[int, ...], scale: float, n: int, a: AssignedHits = a) -> float:
            spread = scale * robust_sigma(a.delta_beats[np.isin(a.step, steps)])
            return within(SWING_TOLERANCE, spread, n, floor=0.3)

        c16 = sure(off16, 200.0, n16) if s16 is not None else 0.0
        c8 = sure(off8, 100.0, n8) if s8 is not None else 0.0
        return s16, s8, inst, c16, c8
    return None, None, None, 0.0, 0.0


def _placement_offset(
    stats: list[PositionStat],
    sub: int,
    s16: float | None,
    s8: float | None,
    beat_ms: float,
    straight_share: float = 0.3,
) -> float:
    """Where the instrument sits relative to the grid, without reading swing as drag.

    If the straight positions (on the beat, and the "&" in binary feel) hold a fair share of the
    hits, use only them: they are immune to swing. Otherwise (an afrobeat snare that rarely lands on
    the beat) use every position, count-weighted, with the measured swing displacement removed.
    """
    straight = (0, 2) if sub == 4 else (0,)
    total = sum(s.count for s in stats)
    on = [s for s in stats if s.step in straight]
    if on and sum(s.count for s in on) >= straight_share * total:
        n = np.array([s.count for s in on], dtype=float)
        return float(np.sum(n * np.array([s.offset_ms for s in on])) / n.sum())

    def swing_ms(step: int) -> float:
        if sub == 4:
            if step in (1, 3) and s16 is not None:
                return (s16 - 50.0) / 200.0 * beat_ms
            if step == 2 and s8 is not None:
                return (s8 - 50.0) / 100.0 * beat_ms
            return 0.0
        if step == 2 and s8 is not None:
            return (s8 / 100.0 - 2.0 / 3.0) * beat_ms
        return 0.0

    n = np.array([s.count for s in stats], dtype=float)
    off = np.array([s.offset_ms - swing_ms(s.step) for s in stats])
    return float(np.sum(n * off) / n.sum())


def _placement_confidence(resid: np.ndarray, hits: int) -> float:
    spread = robust_sigma(resid) if len(resid) else PLACEMENT_TOLERANCE_MS
    return within(PLACEMENT_TOLERANCE_MS, spread, hits, floor=3.0)


KIT = ("kick", "snare", "hihat")


@register
class GrooveDNA(Analyzer):
    name = "groove"
    version = "0.6.1"
    requires = ("voices", "grid")
    config_model = GrooveConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> GrooveReport:
        return analyze_groove(inputs["voices"], inputs["grid"], self.config)  # type: ignore[arg-type]


def analyze_groove(hits: DrumHits, grid: Grid, cfg: GrooveConfig | None = None) -> GrooveReport:
    cfg = cfg or GrooveConfig()
    # 1. Feel: which grid explains the hit phases better.
    times, vel, _ = hits.union()
    _, phases, _ = grid.locate(times)
    rb, rt = feel_residuals(phases, vel)
    feel: Feel = "binary" if rb <= rt else "ternary"
    # Everything below is read against the beat: none of it can be surer than the beat itself.
    # An octave apart (most of its misses) the feel is still read right.
    q = 0.5 + 0.5 * grid.tempo_confidence
    contrast = min(1.0, 2 * abs(rb - rt) / max(rb, rt, 1e-6))
    feel_conf = clamp01(q * count_confidence(len(times), 8) * (0.6 + 0.4 * contrast))
    sub = 4 if feel == "binary" else 3
    assigned = assign_all(hits, grid, sub)

    # 2. Swing.
    s16, s8, swing_inst, c16, c8 = _swing(assigned, sub)
    swing_16 = (
        Measured(value=round(s16, 1), confidence=clamp01(q * c16), unit="%")
        if s16 is not None
        else None
    )
    swing_8 = (
        Measured(value=round(s8, 1), confidence=clamp01(q * c8), unit="%")
        if s8 is not None
        else None
    )

    # 3. Per-instrument placement, jitter and ghost notes.
    instruments: list[InstrumentGroove] = []
    all_resid: list[np.ndarray] = []
    medians: dict[str, float] = {}
    placed: dict[str, float] = {}
    for inst, a in assigned.items():
        if len(a) == 0:
            continue
        resid, stats, _ = _systematic(a, sub, cfg.min_group)
        if inst in KIT:
            # Timing style is judged on the kit: percussion detection is looser (finding 19) and
            # keeps its own jitter in its row.
            all_resid.append(resid)
        mean_off = _placement_offset(stats, sub, s16, s8, 60000.0 / grid.bpm)
        medians[inst] = mean_off
        placed[inst] = _placement_confidence(resid, len(a))
        placement: Placement = (
            "laid_back"
            if mean_off > cfg.placement_threshold_ms
            else "ahead"
            if mean_off < -cfg.placement_threshold_ms
            else "on_grid"
        )
        ghosts = None
        if inst == "snare" and sub == 4:
            backbeat = np.isin(a.bar_step, (4, 12))
            if backbeat.sum() >= 4:
                ref = np.median(hits.get("snare").level_db[backbeat])
                ghost = (hits.get("snare").level_db < ref - cfg.ghost_db_below_backbeat) & ~backbeat
                ghosts = int(ghost.sum())
        own, _, _, own_conf, _ = _swing({inst: a}, sub)
        instruments.append(
            InstrumentGroove(
                swing_16=Measured(
                    value=round(own, 1),
                    confidence=clamp01(q * own_conf),
                    unit="%",
                )
                if own is not None
                else None,
                instrument=inst,
                hits=len(a),
                offset_ms=Measured(
                    value=round(mean_off, 2),
                    confidence=clamp01(q * placed[inst]),
                    unit="ms",
                ),
                placement=placement,
                jitter_ms=round(robust_sigma(resid), 2) if len(resid) else 0.0,
                positions=stats,
                ghost_notes=ghosts,
            )
        )

    # 4. Humanisation: random timing spread once the systematic groove is removed.
    pooled = np.concatenate(all_resid) if all_resid else np.array([])
    sigma = robust_sigma(pooled) if len(pooled) >= 8 else 0.0
    human = float(np.sqrt(max(sigma**2 - cfg.detector_noise_ms**2, 0.0)))
    style: TimingStyle = (
        "quantized"
        if human < cfg.quantized_max_ms
        else "lightly_humanized"
        if human < cfg.light_human_max_ms
        else "human"
    )
    h_conf = clamp01(q * count_confidence(len(pooled), 32))

    # "vs kick" means against the kick ON THE BEAT (ADR-0003), not the kick's average placement:
    # syncopated, swung kicks would otherwise move the reference with the swing estimate.
    relative = {}
    kick = assigned.get("kick")
    if kick is not None and int(np.sum(kick.step == 0)) >= 4:
        kick_ref = float(np.median(kick.offset_ms[kick.step == 0]))
        for inst in ("snare", "hihat", "perc"):
            if inst in medians:
                relative[f"{inst}_vs_kick"] = Measured(
                    value=round(medians[inst] - kick_ref, 2),
                    confidence=clamp01(q * placed[inst]),
                    unit="ms",
                )

    # 5. Accent profile and template over one bar.
    steps = sub * grid.beats_per_bar
    accent: dict[str, list[float]] = {}
    pool_off: list[list[float]] = [[] for _ in range(steps)]
    pool_vel: list[list[float]] = [[] for _ in range(steps)]
    for inst, a in assigned.items():
        prof = np.zeros(steps)
        for s in range(steps):
            sel = a.bar_step == s
            if sel.any():
                prof[s] = float(a.velocity[sel].mean())
                pool_off[s].extend(a.delta_beats[sel].tolist())
                pool_vel[s].extend(a.velocity[sel].tolist())
        accent[inst] = [round(v, 3) for v in prof]

    step_off = [float(np.median(o)) if o else 0.0 for o in pool_off]
    # Steps without data inherit the median offset of the same position within the beat.
    for s in range(steps):
        if not pool_off[s]:
            same = [step_off[j] for j in range(s % sub, steps, sub) if pool_off[j]]
            step_off[s] = float(np.median(same)) if same else 0.0
    vmax = max((np.mean(v) for v in pool_vel if v), default=1.0)
    template = GrooveTemplate(
        steps_per_beat=sub,
        beats_per_bar=grid.beats_per_bar,
        offsets_beats=[round(o, 5) for o in step_off],
        velocities=[round(float(np.mean(v)) / vmax, 3) if v else 0.0 for v in pool_vel],
        has_data=[bool(v) for v in pool_off],
        reference_bpm=round(grid.bpm, 3),
    )

    return GrooveReport(
        feel=Measured(value=feel, confidence=feel_conf),
        swing_16=swing_16,
        swing_8=swing_8,
        swing_source=swing_inst,
        humanization_ms=Measured(value=round(human, 2), confidence=h_conf, unit="ms"),
        timing_style=Measured(value=style, confidence=h_conf),
        instruments=instruments,
        relative_offsets_ms=relative,
        accent_profile=accent,
        template=template,
    )
