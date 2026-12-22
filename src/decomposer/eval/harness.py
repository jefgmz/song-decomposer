"""Eval harness: score analyzers against known truth and enforce thresholds.yaml."""

from __future__ import annotations

import json
import subprocess
import time
import zlib
from dataclasses import asdict, dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from decomposer.analyzers.beats import BeatEvidence, track
from decomposer.analyzers.drums import INSTRUMENTS, detect_drums
from decomposer.analyzers.grid import Grid, fit_grid
from decomposer.analyzers.groove import GrooveReport, analyze_groove
from decomposer.analyzers.patterns import match_patterns
from decomposer.analyzers.pocket import measure_pocket
from decomposer.analyzers.voices import VOICED_INSTRUMENTS, split_voices
from decomposer.core.graph import AnalyzerSkipped
from decomposer.eval.metrics import abs_err, onset_score
from decomposer.eval.oracle import oracle_grid, oracle_hits
from decomposer.eval.synth import SCENARIOS, GrooveSpec, generate, render, render_events
from decomposer.i18n import t


def load_thresholds() -> dict[str, Any]:
    text = resources.files("decomposer.eval").joinpath("thresholds.yaml").read_text()
    return yaml.safe_load(text)


@dataclass
class Check:
    name: str
    value: Any
    limit: Any
    passed: bool


@dataclass
class CaseResult:
    name: str
    checks: list[Check] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def check_max(self, name: str, value: float | None, limit: float) -> None:
        if value is None or (isinstance(value, float) and np.isnan(value)):
            return
        self.checks.append(Check(name, round(float(value), 3), f"≤ {limit}", bool(value <= limit)))

    def check_min(self, name: str, value: float, limit: float) -> None:
        self.checks.append(Check(name, round(float(value), 3), f"≥ {limit}", bool(value >= limit)))

    def check_eq(self, name: str, value: Any, expected: Any) -> None:
        """expected may be a list: any of them is right."""
        if isinstance(expected, list):
            self.checks.append(
                Check(name, value, " | ".join(map(str, expected)), value in expected)
            )
            return
        self.checks.append(Check(name, value, expected, value == expected))


def _groove_errors(est: GrooveReport, ref: GrooveReport) -> dict[str, float | None]:
    out: dict[str, float | None] = {
        "humanization": abs_err(est.humanization_ms.value, ref.humanization_ms.value),
        "swing_16": abs_err(
            est.swing_16.value if est.swing_16 else None,
            ref.swing_16.value if ref.swing_16 else None,
        ),
        "swing_8": abs_err(
            est.swing_8.value if est.swing_8 else None, ref.swing_8.value if ref.swing_8 else None
        ),
    }
    for key, m in ref.relative_offsets_ms.items():
        e = est.relative_offsets_ms.get(key)
        out[f"offset_{key}"] = abs_err(e.value if e else None, m.value)
    return out


def _downbeat_ok(grid: Grid, true_first: float, period: float) -> bool:
    starts = grid.beats[grid.downbeat_index :: grid.beats_per_bar]
    rel = (true_first - starts) / (period * grid.beats_per_bar)
    return bool(np.min(np.abs(rel - np.round(rel))) * grid.beats_per_bar < 0.1)


# ---------------------------------------------------------------- synthetic suite


def evaluate_scenario(spec: GrooveSpec, th: dict[str, Any]) -> CaseResult:
    t0 = time.perf_counter()
    res = CaseResult(spec.name)
    over = th.get("overrides", {}).get(spec.name, {})
    perf = generate(spec)
    rendered = render(perf)
    sr, dur = rendered.drums.sr, rendered.drums.duration

    x = rendered.drums.mono()
    raw = detect_drums(x, sr)
    grid = fit_grid(raw, dur, mix=x, sr=sr, neural=track(rendered.mix.mono(), sr))
    hits, _ = split_voices(raw, grid, x, sr)  # snare vs percussion: what the report uses
    for inst in VOICED_INSTRUMENTS:
        truth = perf.times(inst)
        if inst == "perc" and len(truth) == 0 and len(hits.get(inst)) == 0:
            continue
        s = onset_score(hits.get(inst).times, truth)
        res.metrics[f"onset_{inst}"] = asdict(s)
        f1_min = over.get("onset_f1_min", {}).get(inst, th["onset_f1_min"])
        res.check_min(f"{inst} F1", s.f1, f1_min)
        if s.n_ref and s.n_est:
            res.check_max(f"{inst} timing MAE ms", s.timing_mae_ms, th["onset_mae_ms_max"])
            bias_max = over.get("onset_bias_ms_max", {}).get(inst, th["onset_bias_ms_max"])
            res.check_max(f"{inst} |bias| ms", abs(s.bias_ms), bias_max)

    true_bpm = 60.0 / float(np.mean(np.diff(perf.beats)))
    if over.get("half_time") and abs(grid.bpm * 2 / true_bpm - 1) < 0.02:
        true_bpm /= 2  # the same music, counted the way most people do
    live = spec.tempo_drift_bpm != 0
    res.check_max(
        "tempo error BPM",
        abs(grid.bpm - true_bpm),
        th["tempo_bpm_err_max_live"] if live else th["tempo_bpm_err_max"],
    )
    req = set(th.get("require", []))
    if "click_locked" in req:
        res.check_eq("constant tempo", grid.click_locked, not live)
    if "downbeat" in req:
        ok = _downbeat_ok(grid, perf.beats[0], 60 / spec.bpm)
        if not ok and over.get("two_beat_loop"):
            ok = _downbeat_ok(grid, perf.beats[2], 60 / spec.bpm)
        res.check_eq("downbeat", ok, True)

    groove = analyze_groove(hits, grid)
    oracle = analyze_groove(
        oracle_hits(
            {i: perf.times(i) for i in VOICED_INSTRUMENTS},
            {i: perf.velocities(i) for i in VOICED_INSTRUMENTS},
        ),
        oracle_grid(perf.beats, dur, perf.times("kick")),
    )
    if "feel" in req:
        res.check_eq("feel", groove.feel.value, oracle.feel.value)
    errs = _groove_errors(groove, oracle)
    res.metrics["groove_errors"] = errs
    res.check_max("swing16 error pts", errs["swing_16"], th["swing_err_max"])
    res.check_max("swing8 error pts", errs["swing_8"], th["swing_err_max"])
    res.check_max("humanization error ms", errs["humanization"], th["humanization_err_max_ms"])
    for key, v in errs.items():
        if key.startswith("offset_"):
            res.check_max(f"{key[7:]} error ms", v, th["offset_err_max_ms"])

    if "pattern" in req:
        pr = match_patterns(hits, grid)
        res.check_eq(
            "pattern", pr.best.value if pr.best else None, over.get("pattern", spec.pattern)
        )

    if spec.bass != "none" and "bass_role" in req:
        try:
            pk = measure_pocket(rendered.bass.mono(), sr, hits, grid, 1.0)
            expected = "locked_to_kick" if spec.bass == "locked" else "offbeat"
            res.check_eq("bass role", pk.role.value, expected)
            if spec.bass == "locked" and pk.pocket_ms:
                res.check_max(
                    "pocket error ms",
                    abs(pk.pocket_ms.value - spec.bass_offset_ms),
                    th["pocket_err_max_ms"],
                )
        except AnalyzerSkipped as e:
            res.checks.append(Check("bass role", f"skipped: {e}", "measured", False))
    res.seconds = time.perf_counter() - t0
    return res


def run_synthetic(names: list[str] | None = None) -> list[CaseResult]:
    th = load_thresholds()["synthetic"]
    specs = [SCENARIOS[n] for n in names] if names else list(SCENARIOS.values())
    return [evaluate_scenario(s, th) for s in specs]


# ---------------------------------------------------------------- GMD suite


def evaluate_gmd(
    limit: int = 40, root: Path | None = None
) -> tuple[list[CaseResult], dict[str, Any]]:
    from decomposer.eval.gmd import fetch_gmd, load_index, load_performance, select

    th = load_thresholds()["gmd"]
    root = root or fetch_gmd()
    results = []
    for row in select(load_index(root), limit):
        t0 = time.perf_counter()
        perf = load_performance(root, row)
        res = CaseResult(f"{perf.id} [{perf.style} {perf.bpm:.0f}bpm]")
        if sum(1 for e in perf.events if e.inst == "kick") < 8:
            res.metrics["skipped"] = "fewer than 8 kicks"
            results.append(res)
            continue
        drums, _ = render_events(
            perf.events, perf.duration, seed=zlib.crc32(perf.id.encode())
        )  # deterministic across runs
        peak = max(np.abs(drums).max(), 1e-9) / 0.89
        x = drums / peak
        raw = detect_drums(x, 44100)
        try:
            grid = fit_grid(raw, perf.duration, mix=x, sr=44100, neural=track(x, 44100))
        except AnalyzerSkipped as e:
            res.metrics["skipped"] = str(e)
            results.append(res)
            continue
        # GMD has no percussion class (toms are don't-care): score snare after the split, so a
        # snare wrongly sent to percussion counts as a miss.
        hits, split = split_voices(raw, grid, x, 44100)
        res.metrics["voice_split_k"] = split.k
        for inst in INSTRUMENTS:
            s = onset_score(hits.get(inst).times, perf.times(inst), ignore=perf.ignored())
            res.metrics[f"onset_{inst}"] = asdict(s)
        res.metrics["tempo_err_bpm"] = abs(grid.bpm - perf.bpm)
        ratio = grid.bpm / perf.bpm
        res.metrics["tempo_level"] = (
            "exact"
            if abs(ratio - 1) < 0.04
            else "octave"
            if min(abs(ratio - 2), abs(ratio - 0.5)) < 0.08
            else "wrong"
        )
        groove = analyze_groove(hits, grid)
        # Toms are percussion in the voiced taxonomy: the oracle gets them too, so pooled measures
        # (swing, humanization) compare like with like.
        toms = [e for e in perf.events if e.inst == "tom"]
        truth = oracle_hits(
            {**{i: perf.times(i) for i in INSTRUMENTS}, "perc": np.array([e.time for e in toms])},
            {
                **{i: perf.velocities(i) for i in INSTRUMENTS},
                "perc": np.array([e.velocity for e in toms]),
            },
        )
        # Two references (ADR-0003): the studio metronome is not observable from audio, so the
        # threshold applies to the grid fitted on the TRUE hits; the metronome one is reported.
        oracle_metro = analyze_groove(
            truth, oracle_grid(perf.beats, perf.duration, perf.times("kick"))
        )
        # The true hits, on a grid that is told where the drummer's beats are: without them it can settle on
        # the off-beat, and a right answer would count as wrong (finding 31).
        told = BeatEvidence.from_times(perf.beats, perf.beats[::4])
        oracle = analyze_groove(truth, fit_grid(truth, perf.duration, neural=told))
        res.metrics["groove_errors"] = _groove_errors(groove, oracle)
        res.metrics["groove_errors_vs_metronome"] = _groove_errors(groove, oracle_metro)
        res.metrics["feel_match"] = groove.feel.value == oracle.feel.value
        res.metrics["oracle"] = {
            "humanization_ms": oracle.humanization_ms.value,
            "relative": {k: v.value for k, v in oracle.relative_offsets_ms.items()},
            "swing_16": oracle.swing_16.value if oracle.swing_16 else None,
        }
        res.seconds = time.perf_counter() - t0
        results.append(res)

    agg = aggregate_gmd(results)
    summary = gmd_checks(agg, th["baseline"], t("GMD: baseline (gate)", "GMD: línea base (gate)"))
    agg["targets"] = gmd_checks(
        agg, th["targets"], t("GMD: targets (not blocking)", "GMD: objetivos (no bloquea)")
    )
    agg["summary"] = summary
    return results, agg


def gmd_checks(agg: dict[str, Any], th: dict[str, float], title: str) -> CaseResult:
    res = CaseResult(title)
    rules = [
        (t("onset F1 (median)", "onset F1 (mediana)"), "onset_f1", "onset_f1_min", "min"),
        (
            t("timing MAE ms (median)", "timing MAE ms (mediana)"),
            "onset_mae_ms",
            "onset_mae_ms_max",
            "max",
        ),
        (
            t("offset error ms (median)", "offset error ms (mediana)"),
            "offset_err_ms",
            "offset_err_max_ms",
            "max",
        ),
        (
            t("humanization error ms (median)", "humanization error ms (mediana)"),
            "humanization_err_ms",
            "humanization_err_max_ms",
            "max",
        ),
        (
            t("swing16 error pts (median)", "swing16 error pts (mediana)"),
            "swing16_err",
            "swing_err_max",
            "max",
        ),
        (
            t("tempo error BPM (median)", "tempo error BPM (mediana)"),
            "tempo_err_bpm",
            "tempo_bpm_err_max",
            "max",
        ),
        (
            t("tempo at the wrong metrical level", "tempo nivel métrico equivocado"),
            "tempo_wrong_rate",
            "tempo_wrong_rate_max",
            "max",
        ),
        ("tempo ×2 / ×½ (half-time)", "tempo_octave_rate", "tempo_octave_rate_max", "max"),
        (t("feel agreement", "acuerdo de feel"), "feel_agreement", "feel_agreement_min", "min"),
    ]
    for label, key, th_key, kind in rules:
        if th_key not in th:
            continue
        if kind == "min":
            res.check_min(label, agg[key], th[th_key])
        else:
            res.check_max(label, agg[key], th[th_key])
    return res


def aggregate_gmd(results: list[CaseResult]) -> dict[str, Any]:
    def med(vals: list[float]) -> float:
        v = [x for x in vals if x is not None and not np.isnan(x)]
        return float(np.median(v)) if v else float("nan")

    scored = [r for r in results if "skipped" not in r.metrics]
    # Groove errors only mean something when the beat is the same musical unit as the reference;
    # half/double-time readings are counted separately (they are reported as alternatives).
    ok = [r for r in scored if r.metrics.get("tempo_level") == "exact"]
    levels = [r.metrics.get("tempo_level") for r in scored]
    f1 = [
        r.metrics[f"onset_{i}"]["f1"]
        for r in ok
        for i in INSTRUMENTS
        if r.metrics[f"onset_{i}"]["n_ref"]
    ]
    mae = [
        r.metrics[f"onset_{i}"]["timing_mae_ms"]
        for r in ok
        for i in INSTRUMENTS
        if r.metrics[f"onset_{i}"]["n_ref"]
    ]

    # The gate scores the kit (snare, hats vs kick). GMD has no percussion class and its toms are
    # don't-care for detection, so perc_vs_kick (tom fills) is reported apart, not gated.
    def kit_offsets(errs: dict) -> list[float]:
        return [
            v
            for k, v in errs.items()
            if k.startswith("offset_") and not k.startswith("offset_perc") and v is not None
        ]

    off = [v for r in ok for v in kit_offsets(r.metrics["groove_errors"])]
    perc_off = [
        v for r in ok if (v := r.metrics["groove_errors"].get("offset_perc_vs_kick")) is not None
    ]
    per_inst = {
        i: med([r.metrics[f"onset_{i}"]["f1"] for r in ok if r.metrics[f"onset_{i}"]["n_ref"]])
        for i in INSTRUMENTS
    }
    return {
        "files": len(results),
        "scored": len(ok),
        "tempo_exact_rate": levels.count("exact") / len(levels) if levels else float("nan"),
        "tempo_octave_rate": levels.count("octave") / len(levels) if levels else float("nan"),
        "tempo_wrong_rate": levels.count("wrong") / len(levels) if levels else float("nan"),
        "onset_f1": med(f1),
        "onset_f1_by_instrument": per_inst,
        "onset_mae_ms": med(mae),
        "offset_err_ms": med(off),
        "perc_offset_err_ms": med(perc_off) if perc_off else None,
        "humanization_err_ms": med([r.metrics["groove_errors"]["humanization"] for r in ok]),
        "offset_err_ms_vs_metronome": med(
            [v for r in ok for v in kit_offsets(r.metrics["groove_errors_vs_metronome"])]
        ),
        "swing16_err": med([r.metrics["groove_errors"]["swing_16"] for r in ok]),
        "tempo_err_bpm": med([r.metrics["tempo_err_bpm"] for r in ok]),
        "feel_agreement": float(np.mean([r.metrics["feel_match"] for r in ok]))
        if ok
        else float("nan"),
    }


# ---------------------------------------------------------------- persistence


def _git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def save_results(
    suite: str,
    results: list[CaseResult],
    extra: dict[str, Any] | None = None,
    out_dir: Path = Path("eval_results"),
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{suite}_{stamp}_{_git_sha()}.json"
    payload = {
        "suite": suite,
        "git": _git_sha(),
        "time": stamp,
        "passed": all(r.passed for r in results),
        "cases": [
            {
                "name": r.name,
                "passed": r.passed,
                "seconds": round(r.seconds, 2),
                "checks": [asdict(c) for c in r.checks],
                "metrics": r.metrics,
            }
            for r in results
        ],
        "extra": {k: v for k, v in (extra or {}).items() if k not in ("summary", "targets")},
    }
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path
