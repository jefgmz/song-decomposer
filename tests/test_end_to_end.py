import json

import pytest

from decomposer.eval.harness import run_synthetic
from decomposer.eval.synth import SCENARIOS, generate, render
from decomposer.pipeline import analyze_audio

pytestmark = pytest.mark.slow


def test_pipeline_writes_report_and_artifacts(tmp_path):
    r = render(generate(SCENARIOS["tech_house_swing"]))
    out = analyze_audio(
        r.drums, "th.wav", tmp_path, separator="passthrough", use_cache=False, langs=("en", "es")
    )
    rep = out.report
    assert rep.tempo.bpm.value == pytest.approx(125.0, abs=0.05)
    assert rep.groove.swing_16.value == pytest.approx(56.0, abs=1.5)
    assert rep.patterns.best.value == "four_on_the_floor"
    assert "key" in rep.skipped  # drum-only input
    for name in (
        "report.md",
        "report.json",
        "report.es.md",
        "report.es.json",
        "drums.mid",
        "drums_quantized.mid",
        "groove.json",
        "groove_template.mid",
    ):
        assert (tmp_path / name).exists(), name
    assert json.loads((tmp_path / "report.json").read_text())["schema_version"] == "0.2"
    assert "Swing de semicorcheas" in (tmp_path / "report.es.md").read_text()
    english = (tmp_path / "report.md").read_text()
    assert "swing" in english.lower() and "semicorcheas" not in english


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_synthetic_scenario_meets_thresholds(name):
    (res,) = run_synthetic([name])
    failed = [f"{c.name}={c.value} ({c.limit})" for c in res.checks if not c.passed]
    assert not failed, failed
