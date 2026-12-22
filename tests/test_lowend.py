import numpy as np

from decomposer.analyzers.drums import detect_drums
from decomposer.dsp.lowend import low_end_shape
from decomposer.eval.metrics import onset_score
from decomposer.eval.synth import SCENARIOS, bass_note, generate, kick, render

SR = 44100


def _shape(sound: np.ndarray) -> tuple[float, float]:
    x = np.concatenate([np.zeros(SR // 10), sound, np.zeros(SR // 2)])
    sweep, sustain = low_end_shape(x, SR, np.array([0.1]))
    return float(sweep[0]), float(sustain[0])


def test_a_kick_drops_in_pitch_and_a_bass_note_holds_it():
    k_sweep, _ = _shape(kick(SR, np.random.default_rng(0)))
    b_sweep, b_sustain = _shape(bass_note(SR, 82.41, 0.22))
    assert k_sweep > 1.5
    assert 0.95 < b_sweep < 1.05
    assert b_sustain > -6.0


def test_bass_left_in_the_drum_stem_is_not_read_as_kicks():
    perf = generate(SCENARIOS["tech_house_bass_bleed"])
    r = render(perf)
    hits = detect_drums(r.drums.mono(), r.drums.sr)
    kicks = hits.get("kick").times
    assert onset_score(kicks, perf.times("kick")).f1 >= 0.97
    # Not one detected kick sits on a bass note (the rolling line never lands on a kick).
    bass = perf.times("bass")
    assert np.min(np.abs(kicks[:, None] - bass[None, :]), axis=1).min() > 0.025
