import mido
import numpy as np

from decomposer.analyzers.drums import DrumHits, HitTrack
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.groove import GrooveTemplate
from decomposer.exporters.midi import PPQ, TickMap, apply_groove, write_drums_midi
from decomposer.rhythm import TEMPLATES_BY_KEY, best_template_score, template_vectors


def grid_for(bpm: float, n: int = 40, start: float = 0.25) -> Grid:
    beats = start + np.arange(n) * 60 / bpm
    return Grid(beats, 0, 4, bpm, True, 0.0, "kick", 1.0, 1.0, [])


def test_tickmap_round_trips_through_the_beat_grid():
    g = grid_for(120)
    tm = TickMap(g.beats, 0.0)
    t = np.array([0.25, 0.75, 0.751, 3.1234])  # 120 BPM: one beat = 0.5 s
    ticks = tm.ticks(t)
    assert ticks[0] == 0 and ticks[1] == PPQ
    back = np.interp(ticks / PPQ, np.arange(len(g.beats)), g.beats)
    assert np.max(np.abs(back - t)) < 0.6e-3  # within one tick at 120 BPM


def test_drums_midi_keeps_microtiming_and_bar_one(tmp_path):
    g = grid_for(100)
    late = g.beats[4] + 0.012  # snare 12 ms late on beat 2 of bar 2
    hits = DrumHits(
        {
            "kick": HitTrack(g.beats[[0, 2, 4]], np.zeros(3), np.ones(3)),
            "snare": HitTrack(np.array([late]), np.zeros(1), np.ones(1)),
        },
        "test",
        1.0,
    )
    tm = write_drums_midi(hits, g, tmp_path / "d.mid")
    # Bar 1 is the bar that contains the audio start (it may start before second 0).
    bar = 4 * (g.beats[1] - g.beats[0])
    assert -bar < tm.seconds_at_bar_one() <= 1e-6
    assert (
        abs(
            (g.beats[0] - tm.seconds_at_bar_one()) / bar
            - round((g.beats[0] - tm.seconds_at_bar_one()) / bar)
        )
        < 1e-6
    )
    mid = mido.MidiFile(str(tmp_path / "d.mid"))
    t, snare_tick = 0, None
    for msg in mid.tracks[1]:
        t += msg.time
        if msg.type == "note_on" and msg.note == 38:
            snare_tick = t
    first_bar = int(tm.ticks(np.array([g.beats[0]]))[0])  # the lead-in bars before the first hit
    expected = first_bar + 4 * PPQ + round(0.012 / (60 / 100) * PPQ)
    assert snare_tick == expected


def test_apply_groove_moves_notes_to_the_template(tmp_path):
    src = tmp_path / "in.mid"
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    for step in range(16):
        tr.append(mido.Message("note_on", note=42, velocity=100, time=0 if step == 0 else 60))
        tr.append(mido.Message("note_off", note=42, velocity=0, time=60))
    mid.tracks.append(tr)
    mid.save(str(src))

    offsets = [0.0, 0.03, 0.0, 0.03] * 4  # swing the "e" and "a" by 0.03 beats
    tmpl = GrooveTemplate(
        steps_per_beat=4,
        beats_per_bar=4,
        offsets_beats=offsets,
        velocities=[1.0] * 16,
        has_data=[True] * 16,
        reference_bpm=120,
    )
    n = apply_groove(src, tmpl, tmp_path / "out.mid", timing=1.0)
    assert n == 16
    t, ons = 0, []
    for msg in mido.MidiFile(str(tmp_path / "out.mid")).tracks[0]:
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            ons.append(t)
    assert ons[1] == 120 + round(0.03 * 480)
    assert ons[2] == 240


def test_each_template_is_recognised_from_its_own_pattern():
    for key in ("four_on_the_floor", "dembow", "rock_backbeat", "one_drop", "trap", "steppers"):
        t = TEMPLATES_BY_KEY[key]
        occ = {k: (v if v is not None else np.zeros(16)) for k, v in template_vectors(t).items()}
        bpm = sum(t.bpm_range) / 2
        assert best_template_score(occ, bpm)[1].key == key, key
