import numpy as np
import pytest

from decomposer.analyzers.drums import DEFAULT_PARAMS, detect_drums
from decomposer.dsp.onsets import detect_onsets
from decomposer.eval.metrics import onset_score
from decomposer.eval.synth import SR, clap, hihat, kick

RNG = np.random.default_rng(0)


def place(voice, times, n):
    x = np.zeros(n)
    for t in times:
        v = voice(SR, RNG)
        i = int(round(t * SR))
        x[i : i + len(v)] += v[: n - i]
    return x


def test_kick_onsets_are_sub_millisecond():
    times = np.arange(0.3, 4.0, 0.47)
    x = place(kick, times, int(4.5 * SR))
    est = detect_onsets(x, SR, DEFAULT_PARAMS["kick"]).times
    s = onset_score(est, times)
    assert s.f1 == 1.0
    assert abs(s.bias_ms) < 1.5 and s.timing_mae_ms < 0.3


def test_clap_onset_is_the_first_burst_not_the_loudest():
    times = np.arange(0.3, 3.0, 0.5)
    x = place(clap, times, int(3.5 * SR))
    est = detect_onsets(x, SR, DEFAULT_PARAMS["snare"]).times
    s = onset_score(est, times)
    assert s.f1 == 1.0
    assert abs(s.bias_ms) < 1.0  # bursts at 0, 9, 18 ms: locking onto a later one would be ≥ 9 ms


def test_snare_band_ignores_a_hat_just_before_it():
    """A laid-back snare 20 ms after a hat must keep its own onset (two-stage refinement)."""
    snare_t = np.arange(0.5, 4.0, 0.6)
    x = place(clap, snare_t, int(4.5 * SR)) + place(hihat, snare_t - 0.020, int(4.5 * SR))
    est = detect_drums(x, SR).get("snare").times
    s = onset_score(est, snare_t)
    assert s.recall == 1.0
    assert abs(s.bias_ms) < 1.0


@pytest.mark.parametrize("gap_ms", [40, 60])
def test_fast_hat_runs_are_resolved(gap_ms):
    times = 0.3 + np.arange(12) * gap_ms / 1000
    x = place(hihat, times, int(1.5 * SR))
    est = detect_onsets(x, SR, DEFAULT_PARAMS["hihat"]).times
    assert onset_score(est, times).f1 == 1.0
