import numpy as np

from decomposer.analyzers.tonal import KeyReport, key_probabilities, with_bass_support
from decomposer.core.measure import Measured


def _key(value: str, conf: float) -> KeyReport:
    return KeyReport(
        key=Measured(value=value, confidence=conf), camelot="1A", alternatives=["C major"]
    )


def test_the_bass_adds_an_alternative_but_does_not_decide():
    k = with_bass_support(_key("G# major", 0.3), "G# minor")
    assert k.key.value == "G# major" and k.key.confidence == 0.3
    assert k.alternatives == ["G# minor", "C major"] and "G# minor" in (k.key.note or "")


def test_agreement_or_no_bass_changes_nothing():
    key = _key("A major", 0.3)
    assert with_bass_support(key, None) is key
    assert with_bass_support(key, "A major") is key


def test_every_tonic_is_treated_alike():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(3, 12))
    p = key_probabilities(x)
    assert abs(p.sum() - 1) < 1e-9
    up = key_probabilities(np.roll(x, 5, axis=1))
    assert np.allclose(np.r_[np.roll(p[:12], 5), np.roll(p[12:], 5)], up)
