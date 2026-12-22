import copy

from decomposer.insights.compare import camelot_relation, compare
from decomposer.insights.recipe import recipe, step_names


def m(value, confidence=0.9, note=None):
    return {"value": value, "confidence": confidence, "unit": None, "note": note}


def _report():
    bands = ("sub", "bass", "low_mid", "mid", "high_mid", "air")
    secs = [
        ("intro", "Intro", 0, 16, 0.3),
        ("build", "Build", 16, 24, 0.5),
        ("drop", "Drop", 24, 40, 0.9),
    ]
    return {
        "loudness": {"integrated_lufs": m(-8.0, 1.0), "true_peak_dbtp": -0.5, "plr_db": 9.0},
        "tempo": {"bpm": m(126.0)},
        "key": {"key": m("G# minor"), "camelot": "1A"},
        "groove": {"feel": m("binary"), "swing_16": m(54.0), "relative_offsets_ms": {"snare_vs_kick": m(8.0)}},
        "patterns": {"best": m("four_on_the_floor"), "dominant": {"kick": [1.0, 0, 0, 0] * 4}},
        "sound": {
            "spectral_balance": {"bands": [{"name": n, "lo_hz": 1, "hi_hz": 2, "db": 0.0} for n in bands]},
            "stereo": {"width": 0.4, "sub_mono": m(True)},
            "sidechain": {"detected": m(True), "depth_db": -7.0, "release_ms": 150.0, "target": "bass"},
        },
        "arrangement": {
            "sections": [
                {"index": i, "label": lb, "name": n, "start_bar": a, "end_bar": b, "energy": e,
                 "confidence": 0.8, "layers_in": ["bass"] if lb == "drop" else [], "layers_out": []}
                for i, (lb, n, a, b, e) in enumerate(secs)
            ]
        },
    }  # fmt: skip


def test_a_track_matches_itself():
    r = _report()
    c = compare(r, copy.deepcopy(r))
    assert c["priorities"] == [] and c["gain_match_db"] == {"a": 0.0, "b": 0.0}
    assert {x["status"] for x in c["rows"]} <= {"match", "info"}


def test_differences_become_ranked_advice_in_the_right_direction():
    ref, mine = _report(), _report()
    mine["loudness"]["integrated_lufs"] = m(-14.0, 1.0)
    mine["sound"]["spectral_balance"]["bands"][0]["db"] = -5.0  # weak sub
    mine["sound"]["sidechain"] = {"detected": m(False), "depth_db": None, "release_ms": None}
    c = compare(mine, ref)
    assert c["gain_match_db"] == {"a": 0.0, "b": -6.0}  # turn the louder one down
    rows = {r["key"]: r for r in c["rows"]}
    assert (
        rows["band_sub"]["status"] == "far"
        and "Te falta el sub: 5 dB" in rows["band_sub"]["advice"]
    )
    assert "sube el bajo" in rows["band_sub"]["advice"]
    assert "bajo" in rows["sidechain"]["advice"]
    assert {p["row"] for p in c["priorities"]} == {"band_sub", "sidechain", "loudness"}
    assert c["spectrum"][0]["diff_db"] == -5.0


def test_an_unsure_measurement_never_becomes_advice():
    ref, mine = _report(), _report()
    mine["groove"]["swing_16"] = m(50.0, 0.2)
    row = next(r for r in compare(mine, ref)["rows"] if r["key"] == "swing")
    assert row["advice"] is None and row["status"] == "far"


def test_missing_sections_do_not_break():
    assert compare({}, {})["rows"] == [] and recipe({}) == {"steps": []}
    compare(_report(), {"tempo": None, "sound": {"sidechain": None}})
    r = _report()
    r["groove"]["swing_16"] = r["patterns"]["best"] = None
    compare(r, _report()), recipe(r)


def test_recipe_says_what_to_do():
    steps = {s["title"]: s["detail"] for s in recipe(_report())["steps"]}
    assert "126 BPM" in steps["Tempo"] and steps["Kick"] == "Kick en todos los tiempos."
    assert "54 %" in steps["Swing"] and "+8 ms" in steps["Posición: clap / snare"]
    assert "7 dB" in steps["Sidechain"] and "150 ms" in steps["Sidechain"]
    assert steps["Drop"] == "16 compases desde el compás 25 (entra: bajo)."


def test_counting_and_camelot():
    assert step_names([0, 0, 1, 0] * 4) == "en los contratiempos (&)"
    assert step_names([1, 0, 0, 1] + [0] * 12) == "en 1, 1a"
    assert "bien" in camelot_relation("12A", "1A") and "no son" in camelot_relation("1A", "6A")


def _varied(lufs: float, sub: float) -> dict:
    r = _report()
    r["loudness"]["integrated_lufs"] = m(lufs, 1.0)
    r["sound"]["spectral_balance"]["bands"][0]["db"] = sub
    return r


def test_a_profile_judges_by_how_much_the_references_differ():
    from decomposer.insights.compare import closest, compare_with_profile

    refs = [_varied(-6.0, 0.0), _varied(-9.0, 1.0), _varied(-12.0, 2.0)]
    assert closest(refs) == 1
    c = compare_with_profile(_varied(-12.0, 9.0), refs)
    rows = {r["key"]: r for r in c["rows"]}
    # 3 dB from the median, but one of the references is just as quiet.
    assert rows["loudness"]["status"] == "match" and rows["loudness"]["advice"] is None
    assert rows["loudness"]["range"] == {"lo": "−12 LUFS", "hi": "−6 LUFS", "a_pos": 0.0}
    assert rows["band_sub"]["status"] == "far" and rows["band_sub"]["range"]["a_pos"] == 4.5
    assert [p["row"] for p in c["priorities"]] == ["band_sub"]
    assert (c["spectrum"][0]["b_lo_db"], c["spectrum"][0]["b_hi_db"]) == (0.0, 2.0)
    assert c["gain_match_db"] == {"a": 0.0, "b": -3.0}  # against the track that plays
    compare_with_profile(_report(), [_report(), {}, {"sound": None}])


def test_notes_are_in_audio_seconds_even_when_the_tempo_moves(tmp_path):
    import mido

    from decomposer.insights.notes import read_notes

    mid, tr = mido.MidiFile(ticks_per_beat=480), mido.MidiTrack()
    mid.tracks.append(tr)
    tr += [
        mido.MetaMessage("set_tempo", tempo=500_000, time=0),
        mido.Message("note_on", note=36, velocity=100, time=480),  # 0.5 s
        mido.MetaMessage("set_tempo", tempo=1_000_000, time=0),
        mido.Message("note_off", note=36, velocity=0, time=240),  # half a beat, now 0.5 s
    ]
    mid.save(str(tmp_path / "d.mid"))
    assert read_notes(tmp_path / "d.mid", -0.2) == [[0.3, 0.5, 36, 100]]
    assert read_notes(tmp_path / "missing.mid", 0.0) == []


def test_recipe_tells_layers_with_different_swing_apart():
    r = _report()
    r["groove"]["instruments"] = [
        {"instrument": "hihat", "swing_16": m(54.0)},
        {"instrument": "perc", "swing_16": m(60.0)},
        {"instrument": "kick", "swing_16": None},
    ]
    assert (
        "percusión al 60 %"
        in {s["title"]: s["detail"] for s in recipe(r)["steps"]}["Swing por capa"]
    )
