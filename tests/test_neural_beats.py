import numpy as np

from decomposer.analyzers.beats import BeatEvidence
from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import (
    align_to_hits,
    beats_at,
    choose_tempo,
    fit_grid,
    snap_to_whole_bpm,
)

NO_HITS = DrumHits({}, "none", 1.0)


def _ev(bpm: float, bar: int = 4, first_down: int = 0, n: int = 128, jitter: float = 0.0):
    rng = np.random.default_rng(0)
    t = np.arange(n) * 60 / bpm + rng.normal(0, jitter, n)
    return BeatEvidence.from_times(t, t[first_down::bar])


def test_a_dotted_pulse_is_corrected_and_agreement_is_surer():
    bpm, sure = choose_tempo(_ev(87.0), (116.0, 0.8))  # hits repeat every dotted beat
    assert abs(bpm - 87) < 0.5
    assert choose_tempo(_ev(126.0), (126.0, 0.8))[1] > max(0.9, sure)


def test_doubt_is_said():
    half = choose_tempo(_ev(180.0, jitter=0.06), (90.0, 0.4))[1]
    assert half < 0.8
    assert choose_tempo(None, None) is None


def test_a_song_without_drums_has_a_grid():
    g = fit_grid(NO_HITS, 64.0, neural=_ev(120.0))
    assert abs(g.bpm - 120) < 0.1 and g.beats_per_bar == 4
    err = np.abs(g.beats[:, None] - np.arange(200) * 0.5).min(axis=1)
    assert np.median(err) < 0.01


def test_a_waltz_is_in_three():
    g = fit_grid(NO_HITS, 60.0, neural=_ev(150.0, bar=3, first_down=1))
    assert g.beats_per_bar == 3 and g.to_report().time_signature == "3/4"
    first = g.beats[g.downbeat_index :: 3]
    assert np.median(np.abs(first[:, None] - (0.4 + np.arange(60) * 1.2)).min(axis=1)) < 0.02


def test_missing_and_doubled_beats_do_not_shift_the_count():
    t = np.arange(64) * 0.5
    broken = np.sort(np.r_[np.delete(t, [10, 30, 31]), t[40] + 0.1])
    pulse = BeatEvidence.from_times(broken, t[::4]).pulse()
    assert len(pulse) == 64 and np.abs(pulse - t).max() < 0.02


def test_a_pulse_counted_twice_as_fast_keeps_the_half_with_the_downbeats():
    ev = _ev(240.0, bar=8, first_down=1)
    got = beats_at(120.0, ev, np.zeros(0), np.zeros(0), 32.0)
    assert np.allclose(got[:4], ev.beats[1:9:2], atol=1e-6)


def test_a_late_pulse_moves_to_where_most_kicks_are():
    beats = np.arange(200) * 0.48
    late = beats + 0.05
    # A few very late kicks, all alike, against many on time.
    kicks = np.sort(np.r_[beats[:150], beats[150:180] + 0.06])
    assert abs(np.median(align_to_hits(late, kicks) - beats)) < 0.008


def test_whole_tempos_are_whole():
    beats = np.arange(32) * 60 / 126.01
    assert abs(60 / np.diff(snap_to_whole_bpm(beats)).mean() - 126) < 1e-6
    off = np.arange(800) * 60 / 126.2
    assert snap_to_whole_bpm(off) is off
