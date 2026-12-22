"""Product text in English and Spanish (decomposer/i18n.py)."""

import re

from fastapi.testclient import TestClient

from decomposer import i18n


def test_the_language_is_picked_per_call():
    with i18n.use("en"):
        assert i18n.t("{n} notes", "{n} notas", n=3) == "3 notes"
        with i18n.use("es-MX"):
            assert i18n.t("{n} notes", "{n} notas", n=3) == "3 notas"
        assert i18n.current() == "en"
    assert i18n.parse("fr") == "en" and i18n.parse("es_ES.UTF-8") == "es"
    assert (
        i18n.report_name("en") == "report.json" and i18n.report_name("es", "md") == "report.es.md"
    )


def test_text_writing_analyzers_cache_per_language():
    from decomposer.core.graph import Analyzer, Pipeline

    class Words(Analyzer):
        name, version, localized = "words", "1", True

        def run(self, ctx, inputs):
            return i18n.t("hello", "hola")

    class Number(Analyzer):
        name, version = "number", "1"

        def run(self, ctx, inputs):
            return 1

    key = Pipeline._key
    with i18n.use("en"):
        a, n = key(Words(), "x", {}), key(Number(), "x", {})
    with i18n.use("es"):
        assert key(Words(), "x", {}) != a
        assert key(Number(), "x", {}) == n


def test_every_analyzer_that_writes_text_says_so():
    import inspect

    import decomposer.analyzers  # noqa: F401
    from decomposer.core.graph import REGISTRY

    for cls in REGISTRY.values():
        src = inspect.getsource(inspect.getmodule(cls))
        if "t(" in src and "from decomposer.i18n import" in src or "i18n.t(" in src:
            assert cls.localized, f"{cls.name} writes text: set localized = True"


def test_the_api_answers_in_the_language_asked(tmp_path):
    from decomposer.api.app import Settings, create_app

    app = create_app(
        Settings(data_dir=tmp_path, cache_dir=tmp_path / "c", separator="hpss", web_dir=None)
    )
    with i18n.use("en"), TestClient(app, base_url="http://localhost") as client:
        en = client.get("/api/reliability").json()["claims"][0]["basis_text"]
        es = client.get("/api/reliability?lang=es").json()["claims"][0]["basis_text"]
        assert (
            client.get("/api/jobs/nope?lang=es").json()["detail"]
            != client.get("/api/jobs/nope").json()["detail"]
        )
    assert en != es


# ---------------------------------------------------------------- English product text

SPANISH = re.compile(r"[áéíóúñ¿¡]|\b(el|la|los|las|del|compás|compases|tema|bajo)\b", re.IGNORECASE)


def _m(value, confidence=0.95, unit=None):
    return {"value": value, "confidence": confidence, "unit": unit, "note": None}


def _report(bpm=126.0, lufs=-8.0, key="G# minor", camelot="1A", width=0.4, drop_bar=16):
    """A small report with the sections the recipe, the comparison and the Markdown read."""
    return {
        "source": {"file": "x.wav", "duration_s": 200.0, "sample_rate": 44100, "fingerprint": "f"},
        "separation": "hpss",
        "drum_method": "nmf",
        "analyzers": {"grid": "1"},
        "tempo": {
            "bpm": _m(bpm, unit="BPM"), "alternatives_bpm": [bpm / 2], "click_locked": _m(True),
            "drift_ms": 1.0, "first_downbeat_s": _m(-0.2, unit="s"), "time_signature": "4/4",
            "metre": _m("4/4"), "anchor": "kick",
        },
        "key": {"key": _m(key), "camelot": camelot, "alternatives": []},
        "loudness": {
            "integrated_lufs": _m(lufs, 1.0, "LUFS"), "true_peak_dbtp": 0.4, "lra_lu": 3.0,
            "plr_db": 8.0, "crest_db": 9.0,
        },
        "pocket": {
            "bass_onsets": 100, "lock_ratio": _m(0.8), "pocket_ms": _m(-3.0, unit="ms"),
            "offbeat_ratio": 0.1, "role": _m("locked_to_kick"),
        },
        "groove": {"feel": _m("binary"), "swing_16": _m(57.0), "humanization_ms": _m(4.0)},
        "patterns": {
            "dominant": {"kick": [1, 0, 0, 0] * 4, "snare": [0, 0, 0, 0, 1, 0, 0, 0] * 2,
                         "hihat": [0, 0, 1, 0] * 4},
            "steps_per_beat": 4,
        },
        "sound": {
            "stereo": {"width": width, "sub_mono": _m(True)},
            "sidechain": {"detected": _m(True), "depth_db": 5.0, "release_ms": 150.0, "target": "bass"},
            "spectral_balance": {"bands": [
                {"name": "sub", "lo_hz": 20, "hi_hz": 60, "db": 4.0},
                {"name": "mid", "lo_hz": 500, "hi_hz": 2000, "db": -1.0},
            ]},
        },
        "roles": {
            "protagonist": _m("bass"),
            "stems": [{"stem": "drums", "share": 0.5}, {"stem": "bass", "share": 0.4}],
        },
        "bassline": {"root_histogram": {"G#": 0.7, "D#": 0.3}, "range": ["G#1", "D#2"], "movement": _m("riff")},
        "arrangement": {"sections": [
            {"name": "Intro", "label": "intro", "start_bar": 0, "end_bar": drop_bar, "confidence": 0.8,
             "energy": 0.3, "layers_in": ["drums"], "layers_out": []},
            {"name": "Drop", "label": "drop", "start_bar": drop_bar, "end_bar": drop_bar + 32,
             "confidence": 0.8, "energy": 0.9, "layers_in": ["bass"], "layers_out": []},
        ]},
        "alignment": {"bar_one_audio_s": -0.2},
        "artifacts": {"drums_midi": "drums.mid", "groove_json": "groove.json"},
    }  # fmt: skip


def _texts(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v)


def test_the_recipe_is_written_in_english():
    from decomposer.insights.recipe import recipe

    with i18n.use("en"):
        steps = recipe(_report())["steps"]
    assert len(steps) >= 10
    words = " ".join(_texts(steps))
    assert not SPANISH.search(words), SPANISH.search(words)
    assert "Set the project to 126 BPM, 4/4." in words and "G♯ minor" in words


def test_the_comparison_is_written_in_english_and_keeps_its_contract_values():
    from decomposer.insights.compare import compare

    a, b = (
        _report(),
        _report(bpm=124.5, lufs=-6.0, key="A minor", camelot="8A", width=0.8, drop_bar=32),
    )
    with i18n.use("en"):
        en = compare(a, b)
    with i18n.use("es"):
        es = compare(a, b)
    shown = (
        [r["label"] for r in en["rows"]]
        + [r["advice"] or "" for r in en["rows"]]
        + en["arrangement"]["summary"]
    )
    assert not SPANISH.search(" ".join(shown)), SPANISH.search(" ".join(shown))
    assert "124.5 BPM" in " ".join(r["b"] for r in en["rows"]) and "124,5 BPM" in " ".join(
        r["b"] for r in es["rows"]
    )
    # Keys, groups and statuses are compared by the UI: the same in every language.
    for x, y in zip(en["rows"], es["rows"], strict=True):
        assert (x["key"], x["group"], x["status"]) == (y["key"], y["group"], y["status"])
    assert {r["group"] for r in en["rows"]} <= {
        "Mezcla",
        "Dinámica",
        "Groove",
        "Armonía",
        "Arreglo",
        "Roles",
    }


def test_the_markdown_report_is_written_in_english():
    from decomposer.exporters.report import SongReport, render_markdown

    report = SongReport.model_validate(
        {
            k: v
            for k, v in _report().items()
            if k not in ("sound", "roles", "bassline", "arrangement", "patterns", "groove")
        }
    )
    with i18n.use("en"):
        md = render_markdown(report)
    assert "## Summary" in md and "## For your DAW" in md and "| Steady tempo | yes" in md
    assert not SPANISH.search(md), SPANISH.search(md)
    with i18n.use("es"):
        assert "## Resumen" in render_markdown(report)


def test_the_reliability_table_follows_the_language_but_not_its_values():
    from decomposer.insights.reliability import table

    with i18n.use("en"):
        en = table()["claims"]
    with i18n.use("es"):
        es = table()["claims"]
    for x, y in zip(en, es, strict=True):
        assert (x["claim"], x["basis"], x["grade"]) == (y["claim"], y["basis"], y["grade"])
        assert x["grade"] in ("alta", "media", "baja", "sin medir")
    assert not SPANISH.search(" ".join(r["label"] + r["meaning"] + r["basis_text"] for r in en))


def test_a_job_is_told_in_the_language_of_each_request(tmp_path):
    from decomposer.api.jobs import Job, JobStore, Worker

    store = JobStore(tmp_path)

    def boom(job, src, out, on_progress):
        on_progress("separation", 0, 3)
        raise MemoryError

    store.save(Job(id="abc123", filename="x.wav", input_name="input.wav"))
    Worker(store, boom)._run("abc123")
    job = store.get("abc123")
    with i18n.use("en"):
        assert "memory" in job.public()["error"]
    with i18n.use("es"):
        assert "memoria" in job.public()["error"]
    job.stage = "separation"
    with i18n.use("en"):
        assert job.public()["stage"] == "Separating stems"
    with i18n.use("es"):
        assert job.public()["stage"] == "Separando stems"
    job.stage = "Separando stems (Demucs)"  # written by an older version
    assert job.public()["stage"] == "Separando stems (Demucs)"


def test_the_daw_package_is_in_the_language_asked(tmp_path):
    import json
    import zipfile

    from decomposer.api import bundle

    out = tmp_path / "out"
    out.mkdir()
    (out / "report.json").write_text(json.dumps(_report()))
    (out / "report.es.json").write_text(json.dumps(_report()))
    (out / "report.md").write_text("# English")
    (out / "report.es.md").write_text("# Español")
    (out / "drums.mid").write_bytes(b"MThd")
    for lang, readme, md, text in (
        ("en", "README.txt", "analysis.md", "# English"),
        ("es", "LEEME.txt", "analisis.md", "# Español"),
    ):
        with i18n.use(lang):
            z = zipfile.ZipFile(bundle.build(out, "Song"))
        assert {f"Song/{readme}", f"Song/{md}", "Song/drums.mid"} <= set(z.namelist())
        assert z.read(f"Song/{md}").decode() == text
    assert "TODO EMPIEZA EN EL COMPÁS 1" in z.read("Song/LEEME.txt").decode()
    with i18n.use("en"):
        readme = bundle.readme(_report(), -0.2, ["drums", "bass"])
    assert "EVERYTHING STARTS AT BAR 1" in readme
    assert not SPANISH.search(readme), SPANISH.search(readme)
    # An analysis from before bilingual reports has only report.md: both languages ship it.
    (out / "report.es.md").unlink()
    with i18n.use("es"):
        z = zipfile.ZipFile(bundle.build(out, "Song"))
    assert z.read("Song/analisis.md").decode() == "# English"


def test_the_cli_reads_its_language_from_the_command_line(monkeypatch):
    from decomposer.cli import _help_lang

    monkeypatch.delenv("DECOMPOSER_LANG", raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    assert _help_lang(["--lang", "es", "analyze", "--help"]) == "es"
    assert _help_lang(["analyze", "--lang=es"]) == "es"
    assert _help_lang(["analyze"]) == "en"
    monkeypatch.setenv("DECOMPOSER_LANG", "es")
    assert _help_lang(["analyze"]) == "es"


def test_the_report_file_follows_the_language(tmp_path):
    from decomposer.api.app import Settings, create_app
    from decomposer.api.jobs import Job

    app = create_app(
        Settings(data_dir=tmp_path, cache_dir=tmp_path / "c", separator="hpss", web_dir=None),
        start_worker=False,
    )
    store = app.state.store
    job = Job(id="abcdef123456", filename="t.wav", input_name="input.wav", status="done")
    store.save(job)
    out = store.out_dir(job.id)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text("# English")
    (out / "report.es.md").write_text("# Español")
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get(f"/api/jobs/{job.id}/files/report.md?lang=en").text == "# English"
        assert client.get(f"/api/jobs/{job.id}/files/report.md?lang=es").text == "# Español"
