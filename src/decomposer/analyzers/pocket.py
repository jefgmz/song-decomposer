"""PocketMeter: how the bass sits against the kick (lock, lag, offbeat role)."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from decomposer.analyzers.drums import DrumHits, HitTrack
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.separation import Stems
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    register,
)
from decomposer.core.measure import Measured, clamp01, count_confidence
from decomposer.dsp.onsets import OnsetParams, detect_onsets
from decomposer.rhythm import assign

BassRole = Literal["locked_to_kick", "offbeat", "independent"]

BASS_PARAMS = OnsetParams(
    detect_band=(35.0, 300.0),
    refine_band=(35.0, 1200.0),
    detect_smooth_ms=5.0,
    refine_smooth_ms=1.5,
    min_rise_db=5.0,
    min_ioi_ms=50.0,
)


class PocketReport(BaseModel):
    bass_onsets: int
    lock_ratio: Measured[float]  # fraction of bass notes starting with a kick
    pocket_ms: Measured[float] | None  # median (bass - kick) for locked notes
    offbeat_ratio: float  # fraction of bass notes on the "&"
    role: Measured[str]


class PocketConfig(AnalyzerConfig):
    lock_window_ms: float = 35.0
    locked_min_ratio: float = 0.6
    offbeat_min_ratio: float = 0.5


@register
class PocketMeter(Analyzer):
    name = "pocket"
    version = "0.2.0"
    requires = ("separation", "voices", "grid")
    config_model = PocketConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> PocketReport:
        stems: Stems = inputs["separation"]
        bass = stems.get("bass")
        if bass is None:
            raise AnalyzerSkipped(
                "no bass stem (drums-only input)", "no hay stem de bajo (entrada solo de batería)"
            )
        return measure_pocket(
            bass.mono(),
            bass.sr,
            inputs["voices"],
            inputs["grid"],
            stems.quality,
            self.config,  # type: ignore[arg-type]
        )


def measure_pocket(
    bass: np.ndarray,
    sr: int,
    hits: DrumHits,
    grid: Grid,
    quality: float,
    cfg: PocketConfig | None = None,
) -> PocketReport:
    cfg = cfg or PocketConfig()
    onsets = detect_onsets(bass, sr, BASS_PARAMS)
    bt = onsets.times
    if len(bt) < 8:
        raise AnalyzerSkipped(
            f"the bass stem has too few notes ({len(bt)})",
            f"el stem de bajo tiene muy pocas notas ({len(bt)})",
        )
    kick = hits.get("kick").times
    win = cfg.lock_window_ms / 1000
    dts = []
    if len(kick):
        idx = np.clip(np.searchsorted(kick, bt), 1, len(kick) - 1)
        prev, nxt = kick[idx - 1], kick[idx]
        nearest = np.where(np.abs(bt - prev) < np.abs(bt - nxt), prev, nxt)
        d = bt - nearest
        dts = d[np.abs(d) <= win]
    lock = len(dts) / len(bt)

    a = assign(HitTrack(bt, onsets.level_db, np.ones(len(bt))), grid, 4)
    offbeat = float(np.mean(a.step == 2))

    role: BassRole
    if lock >= cfg.locked_min_ratio:
        role = "locked_to_kick"
    elif offbeat >= cfg.offbeat_min_ratio:
        role = "offbeat"
    else:
        role = "independent"
    q = quality * hits.quality
    return PocketReport(
        bass_onsets=len(bt),
        lock_ratio=Measured(
            value=round(lock, 3), confidence=clamp01(q * count_confidence(len(bt), 16))
        ),
        pocket_ms=(
            Measured(
                value=round(float(np.median(dts)) * 1000, 2),
                confidence=clamp01(q * count_confidence(len(dts), 16)),
                unit="ms",
            )
            if len(dts) >= 4
            else None
        ),
        offbeat_ratio=round(offbeat, 3),
        role=Measured(value=role, confidence=clamp01(q * count_confidence(len(bt), 24))),
    )
