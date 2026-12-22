import numpy as np
import pytest

from decomposer.analyzers.arrangement import (
    ArrangementMap,
    ArrangementReport,
    analyze_arrangement,
    name_sections,
    render_markdown_arrangement,
)
from decomposer.analyzers.separation import Stems
from decomposer.core.graph import AnalysisContext
from decomposer.eval.synth_structure import SONG_FORM, SONG_PARTS, StructureSpec, render_structure


@pytest.fixture(scope="module")
def club():
    track = render_structure(StructureSpec(bass_gain=2.5))
    ctx = AnalysisContext(track.mix, "synthetic-club")
    inputs = {"separation": track.stems, "grid": track.grid, "voices": track.hits}
    return track, ArrangementMap().run(ctx, inputs)


@pytest.fixture(scope="module")
def song():
    track = render_structure(StructureSpec(form=SONG_FORM, parts=SONG_PARTS, bpm=100))
    return track, analyze_arrangement(track.mix, track.stems, track.grid, track.hits)


def _starts(r: ArrangementReport) -> list[int]:
    return [s.start_bar for s in r.sections[1:]]


def test_club_sections_and_labels(club):
    track, r = club
    starts = _starts(r)
    assert len(starts) == len(track.truth.boundaries)
    err = np.abs(np.array(starts) - np.array(track.truth.boundaries))
    assert err.max() <= 1
    assert [s.label for s in r.sections] == track.truth.labels
    assert r.form == "intro · build · drop · breakdown · build · drop · outro"
    assert [s.name for s in r.sections] == [
        "Intro", "Build 1", "Drop 1", "Breakdown", "Build 2", "Drop 2", "Outro"
    ]  # fmt: skip
    assert r.phrase_bars in (8, 16)


def test_club_bars_cover_the_track(club):
    track, r = club
    assert len(r.bars) == 96
    assert r.energy_curve == [b.energy for b in r.bars]
    assert r.sections[0].start_bar == 0 and r.sections[-1].end_bar == len(r.bars)
    for a, b in zip(r.sections, r.sections[1:], strict=False):
        assert a.end_bar == b.start_bar
    # Layers follow the parts: no kick and no bass in the breakdown, bass only in the drops.
    assert not any(b.kick for b in r.bars[41:56])
    assert all(b.kick for b in r.bars[2:16])
    assert np.mean([b.layers.bass for b in r.bars[26:40]]) > 0.8
    assert max(b.layers.bass for b in r.bars[:23]) < 0.1
    assert max(b.layers.vocals for b in r.bars) == 0.0
    drop = r.sections[2]
    assert "bass" in drop.layers_in
    assert set(r.sections[3].layers_out) >= {"drums", "bass"}


def test_club_transitions(club):
    track, r = club
    kinds = {(t.bar, t.kind) for t in r.transitions}
    (ko,) = track.truth.kick_out_bars
    assert any(k == "kick_out" and abs(b - ko) <= 1 for b, k in kinds)
    for end in track.truth.riser_end_bars:
        assert any(k == "riser" and end - 9 <= b < end for b, k in kinds)
        assert (end, "drop") in kinds
        assert (end, "impact") in kinds  # crash on the downbeat of each drop
    # Nothing that is not in the track: no stops, no kick-outs elsewhere.
    assert not any(k == "stop" for _, k in kinds)
    assert sum(k == "kick_out" for _, k in kinds) == 1
    assert all(0.0 <= t.confidence <= 1.0 and t.description for t in r.transitions)


def test_song_grammar_when_vocals_lead(song):
    track, r = song
    err = np.abs(np.array(_starts(r)) - np.array(track.truth.boundaries))
    assert len(_starts(r)) == len(track.truth.boundaries) and err.max() <= 1
    assert [s.label for s in r.sections] == track.truth.labels
    assert r.form == "intro · verso · estribillo · verso · estribillo · puente · estribillo · outro"
    assert r.sections[2].name == "Estribillo 1" and r.sections[1].name == "Verso 1"


def test_contract_field_names(club):
    _, r = club
    d = r.model_dump()
    assert set(d) == {"bars", "sections", "transitions", "phrase_bars", "form", "energy_curve"}
    assert set(d["bars"][0]) == {"index", "start_s", "end_s", "energy", "layers", "kick"}
    assert set(d["bars"][0]["layers"]) == {"drums", "bass", "vocals", "other"}
    assert set(d["sections"][0]) == {
        "index", "label", "name", "start_bar", "end_bar", "start_s", "end_s", "energy",
        "confidence", "layers_in", "layers_out", "variations",
    }  # fmt: skip
    assert set(d["transitions"][0]) == {"bar", "time_s", "kind", "description", "confidence"}


def test_drum_only_input_degrades(club):
    track, _ = club
    drums = Stems({"drums": track.stems.get("drums")}, "passthrough", 1.0)
    r = analyze_arrangement(track.mix, drums, track.grid, track.hits)
    assert len(r.bars) == 96 and r.sections
    assert all(b.layers.bass == 0.0 for b in r.bars)


def test_markdown(club):
    _, r = club
    md = "\n".join(render_markdown_arrangement(r))
    assert md.startswith("## Arreglo")
    assert "Drop 1" in md and "kick sale" in md


def test_names_number_repeats_and_parts():
    names = name_sections(["intro", "intro", "drop", "breakdown", "drop", "drop", "outro"])
    assert names == [
        "Intro", "Intro (2ª parte)", "Drop 1", "Breakdown", "Drop 2", "Drop 2 (2ª parte)", "Outro"
    ]  # fmt: skip
