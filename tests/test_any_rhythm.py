"""Patterns, metres and confidences beyond four-on-the-floor (findings 31-34)."""

import numpy as np
import pytest

from decomposer.analyzers.drums import DrumHits, HitTrack
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.patterns import match_patterns
from decomposer.core.measure import within
from decomposer.insights.recipe import recipe, step_names
from decomposer.insights.reliability import CLAIMS, table
from decomposer.rhythm import hit_accents


def _grid(bpm: float, beats_per_bar: int = 4, bars: int = 16) -> Grid:
    return Grid(
        beats=np.arange(bars * beats_per_bar + 1) * 60 / bpm,
        downbeat_index=0,
        beats_per_bar=beats_per_bar,
        bpm=bpm,
        click_locked=True,
        drift_ms=0.0,
        anchor="kick",
        tempo_confidence=0.95,
        downbeat_confidence=0.9,
        alternatives_bpm=[],
    )


def _play(grid: Grid, per_beat: int, **parts: dict[int, float]) -> DrumHits:
    """parts: instrument -> {step of the bar: level in dB}, the same in every bar."""
    step = 60 / grid.bpm / per_beat
    n = grid.beats_per_bar * per_beat
    bars = (len(grid.beats) - 1) // grid.beats_per_bar
    tracks = {}
    for inst, steps in parts.items():
        hits = sorted((b * n + s, db) for b in range(bars) for s, db in steps.items())
        t = np.array([h[0] * step for h in hits])
        db = np.array([h[1] for h in hits], dtype=float)
        tracks[inst] = HitTrack(t, db, 10 ** (db / 20))
    return DrumHits(tracks, "test", 1.0)


def _at(*steps: int, db: float = 0.0) -> dict[int, float]:
    return dict.fromkeys(steps, db)


def test_soft_false_hits_do_not_hide_the_backbeat():
    g = _grid(105)
    snare = {**_at(*range(0, 16, 2), db=-14.0), **_at(4, 12)}
    p = match_patterns(_play(g, 4, kick=_at(0, 8), snare=snare, hihat=_at(*range(0, 16, 2))), g)
    assert p.best is not None and p.best.value == "rock_backbeat"
    assert p.description == "Kick en 1 y 3, caja o clap en 2 y 4, hats en corcheas"


def test_an_unknown_rhythm_is_described_and_not_named():
    g = _grid(97)
    p = match_patterns(_play(g, 4, kick=_at(3, 9), snare=_at(2, 5, 15), hihat=_at(1, 7, 11)), g)
    assert p.best is None and "Kick en 1a y 3e" in p.description


def test_a_waltz_has_three_beats():
    g = _grid(150, beats_per_bar=3)
    p = match_patterns(_play(g, 4, kick=_at(0), snare=_at(4, 8), hihat=_at(0, 4, 8)), g)
    assert p.best is not None and p.best.value == "waltz"
    assert p.beats_per_bar == 3 and len(p.dominant["kick"]) == 12


def test_swing_and_shuffle_are_read_in_triplets():
    g = _grid(140)
    ride = _play(g, 3, kick=_at(0, 6, db=-3.0), hihat=_at(0, 3, 5, 6, 9, 11))
    p = match_patterns(ride, g)
    assert p.steps_per_beat == 3 and p.best is not None and p.best.value == "swing"
    shuffle = _play(g, 3, kick=_at(0, 6), snare=_at(3, 9), hihat=_at(0, 2, 3, 5, 6, 8, 9, 11))
    p = match_patterns(shuffle, g)
    assert p.best is not None and p.best.value == "shuffle"
    assert "hats en corcheas con shuffle" in p.description


def test_one_loud_section_does_not_hush_the_rest():
    level = np.r_[np.zeros(300), np.full(60, 30.0)]  # an extra layer in one drop
    assert hit_accents(level, "kick")[:300].min() > 0.5


def test_confidence_follows_the_spread():
    assert within(2.0, spread=0.5, n=200, floor=0.3) > 0.95
    assert within(2.0, spread=9.0, n=200, floor=0.3) < 0.5
    assert within(2.0, spread=4.0, n=4, floor=0.3) < within(2.0, spread=4.0, n=100, floor=0.3)


@pytest.mark.parametrize(
    ("steps", "per_beat", "text"),
    [
        ([1, 0, 0, 1, 0, 0, 1, 0, 0], 3, "en todos los tiempos"),
        ([1, 0, 0, 0] * 3, 4, "en todos los tiempos"),
        ([1, 0, 1, 0, 0, 0], 3, "en 1, 1l"),
    ],
)
def test_the_recipe_counts_any_metre(steps, per_beat, text):
    assert step_names(steps, per_beat) == text


def test_the_recipe_asks_for_the_metre_of_the_song():
    r = {"tempo": {"bpm": {"value": 150.0, "confidence": 0.9}, "time_signature": "3/4"}}
    assert recipe(r)["steps"][0]["detail"] == "Pon el proyecto a 150 BPM, 3/4."


def test_every_claim_says_how_it_is_known():
    rows = table()["claims"]
    assert [r["claim"] for r in rows] == [c[0] for c in CLAIMS]
    for r in rows:
        assert r["basis_text"] and r["grade"] in ("alta", "media", "baja", "sin medir")
        # Rendered songs are whole songs with hundreds of notes each: ten of them are enough.
        assert (r["right"] is None) or r["n"] >= (10 if r["basis"] == "rendered" else 20)
