"""Readers of the evaluation sets, without their audio (eval/datasets.py)."""

import pytest

from decomposer.eval.datasets import SOURCES, parse_expert_key
from decomposer.eval.reliability import note_f1


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("C minor", "C minor"),
        ("Bb minor dorian", "A# minor"),
        ("Eb major mixolydian", "D# major"),
        ("D_ major", "C# major"),
        ("E major | E minor", None),  # the experts disagreed
        ("Ab other", None),
        ("", None),
    ],
)
def test_expert_keys_are_read_or_left_out(label, key):
    assert parse_expert_key(label) == key


def test_notes_must_match_in_time_and_pitch_once():
    truth = [(1.0, 40), (2.0, 43)]
    assert note_f1([(1.02, 40), (2.0, 43)], truth) == 1.0
    assert note_f1([(1.02, 41), (2.0, 43)], truth) == 0.5
    assert note_f1([(1.0, 40), (1.01, 40)], [(1.0, 40)]) == pytest.approx(2 / 3)


def test_every_archive_is_pinned():
    for url, file, size, digest in SOURCES.values():
        assert url.startswith("https://") and file and size > 100_000_000
        assert digest == "" or digest.split(":")[0] in ("sha256", "md5")


def test_a_constant_render_delay_is_found_and_forgiven():
    from decomposer.eval.reliability import render_lag

    truth = [(0.5 * i, 40 + i % 3) for i in range(40)]
    late = [(t + 0.04, p) for t, p in truth]  # a sampled bass that speaks 40 ms after its note-on
    assert render_lag(late, truth) == pytest.approx(0.04, abs=0.003)
    assert note_f1(late, truth) == 1.0  # 40 ms is still inside ±50 ms ...
    later = [(t + 0.07, p) for t, p in truth]
    assert note_f1(later, truth) == 0.0  # ... 70 ms is not, unless the delay is taken out
    assert note_f1(later, truth, lag=render_lag(later, truth)) == 1.0
