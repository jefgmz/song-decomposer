import numpy as np
import pytest

from decomposer.analyzers.arrangement import analyze_arrangement
from decomposer.analyzers.roles import RoleMap, analyze_roles, render_markdown_roles
from decomposer.analyzers.separation import Stems
from decomposer.core.graph import AnalysisContext, AnalyzerSkipped
from decomposer.eval.synth_structure import SONG_FORM, SONG_PARTS, StructureSpec, render_structure


def _run(spec: StructureSpec):
    track = render_structure(spec)
    arr = analyze_arrangement(track.mix, track.stems, track.grid, track.hits)
    return track, arr, analyze_roles(track.stems, track.grid, arr, track.hits, track.mix.duration)


@pytest.fixture(scope="module")
def bass_led():
    return _run(StructureSpec(bass_gain=2.5))


def test_bass_is_the_protagonist_of_a_tech_house_track(bass_led):
    _, _, r = bass_led
    assert r.protagonist.value == "bass"
    assert r.protagonist.confidence >= 0.7
    shares = {s.stem: s for s in r.stems}
    # Drums carry most of the energy, but they are the rhythm bed, not the protagonist.
    assert shares["drums"].share > shares["bass"].share
    assert shares["bass"].character == "protagonista"
    assert shares["vocals"].character == "ausente"
    assert abs(sum(s.share for s in r.stems) - 1.0) < 1e-2
    assert any("batería" in line for line in r.summary)


def test_by_bar_and_by_section(bass_led):
    _, arr, r = bass_led
    assert set(r.by_bar) == {"drums", "bass", "vocals", "other"}
    total = np.sum([r.by_bar[s] for s in r.by_bar], axis=0)
    assert len(total) == len(arr.bars) and np.allclose(total[:95], 1.0, atol=0.01)
    leads = {s.section_index: s.lead for s in r.by_section}
    assert leads[2] == "bass" and leads[5] == "bass"  # drops
    assert leads[3] == "other"  # breakdown: the pad alone
    assert leads[0] == "drums"  # intro: kick and hats only


def test_low_end_offbeat_vs_locked_bass(bass_led):
    _, _, off = bass_led
    _, _, locked = _run(StructureSpec(bass_gain=2.5, bass="locked"))
    # An off-beat bassline leaves the kick alone; one on the kick piles up on its fundamental.
    assert off.low_end.kick_bass_overlap_db <= -20
    assert locked.low_end.kick_bass_overlap_db >= off.low_end.kick_bass_overlap_db + 20
    assert off.low_end.sub_owner.value in ("bass", "shared")
    assert off.low_end.sub_owner.confidence >= 0.5


def test_synth_lead_and_quiet_bass():
    _, _, r = _run(StructureSpec(lead_gain=1.5, bass_gain=0.5))
    assert r.protagonist.value == "other"
    assert r.low_end.sub_owner.value == "kick"


def test_vocals_lead_a_song():
    _, _, r = _run(StructureSpec(form=SONG_FORM, parts=SONG_PARTS, bpm=100))
    assert r.protagonist.value == "vocals"
    assert r.protagonist.confidence >= 0.7


def test_missing_stems(bass_led):
    track, arr, _ = bass_led
    drums_only = Stems({"drums": track.stems.get("drums")}, "passthrough", 1.0)
    ctx = AnalysisContext(track.mix, "x")
    inputs = {
        "separation": drums_only,
        "grid": track.grid,
        "voices": track.hits,
        "arrangement": arr,
    }
    with pytest.raises(AnalyzerSkipped):
        RoleMap().run(ctx, inputs)
    no_vocals = Stems({k: v for k, v in track.stems.stems.items() if k != "vocals"}, "hpss", 0.6)
    r = analyze_roles(no_vocals, track.grid, arr, track.hits, track.mix.duration)
    assert r.protagonist.value == "bass"
    assert r.protagonist.confidence < 0.8
    assert any("voces" in line for line in r.summary)


def test_contract_and_markdown(bass_led):
    _, _, r = bass_led
    d = r.model_dump()
    assert set(d) == {"protagonist", "stems", "by_section", "by_bar", "low_end", "summary"}
    assert set(d["protagonist"]) == {"value", "confidence", "unit", "note"}
    assert set(d["low_end"]) == {"sub_owner", "kick_bass_overlap_db"}
    assert set(d["stems"][0]) == {"stem", "share", "presence", "character"}
    assert set(d["by_section"][0]) == {"section_index", "lead", "ranking"}
    assert set(d["by_section"][0]["ranking"][0]) == {"stem", "share"}
    assert 2 <= len(r.summary) <= 5
    md = "\n".join(render_markdown_roles(r))
    assert md.startswith("## Roles en la mezcla") and "protagonista" in md
