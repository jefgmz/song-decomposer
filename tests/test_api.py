import io
import json
import time
import zipfile
from pathlib import Path

import mido
import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from decomposer.api.app import Settings, create_app  # noqa: E402
from decomposer.eval.synth import generate, render, scenario  # noqa: E402


@pytest.fixture(scope="module")
def wav_bytes() -> bytes:
    r = render(generate(scenario("tech_house_mix", bars=8)))
    buf = io.BytesIO()
    sf.write(buf, r.mix.samples.T, r.mix.sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    app = create_app(
        Settings(data_dir=data, cache_dir=data / "cache", separator="hpss", web_dir=None)
    )
    with TestClient(app, base_url="http://localhost") as c:
        yield c


def _wait(client: TestClient, job_id: str, timeout: float = 120.0) -> dict:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_upload_analyze_and_download(client: TestClient, wav_bytes: bytes):
    assert client.get("/api/health").json()["separator"] == "hpss"
    r = client.post("/api/jobs", files={"file": ("Mi Tema.wav", wav_bytes, "audio/wav")})
    assert r.status_code == 201
    job = r.json()
    assert job["status"] == "queued" and job["filename"] == "Mi Tema.wav"

    job = _wait(client, job["id"])
    assert job["status"] == "done", job["error"]
    assert job["progress"] == 1.0
    assert abs(job["bpm"] - 126) < 0.5

    # Same file again: same job, no new analysis.
    again = client.post("/api/jobs", files={"file": ("copia.wav", wav_bytes, "audio/wav")})
    assert again.status_code == 200 and again.json()["id"] == job["id"]
    assert [j["id"] for j in client.get("/api/jobs").json()] == [job["id"]]

    report = client.get(f"/api/jobs/{job['id']}/report").json()
    assert report["tempo"]["bpm"]["value"] == job["bpm"]
    assert "peaks" in report["artifacts"]

    peaks = client.get(f"/api/jobs/{job['id']}/files/peaks.json").json()
    assert peaks["sr_peaks"] == 100 and len(peaks["stems"]["mix"]) > 100

    mid = client.get(f"/api/jobs/{job['id']}/files/drums.mid")
    assert mid.status_code == 200 and mid.content[:4] == b"MThd"
    assert "Mi%20Tema%20-%20drums.mid" in mid.headers["content-disposition"]
    assert client.get(f"/api/jobs/{job['id']}/files/../job.json").status_code == 404

    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/jobs/{job['id']}/bundle.zip").content))
    names = z.namelist()
    assert "Mi Tema/drums.mid" in names and "Mi Tema/LEEME.txt" in names
    assert "Mi Tema/stems/mix (original).flac" in names
    # The DAW stem starts exactly at bar 1: the silence in front equals -bar_one_audio_s.
    import soundfile as sf_

    bar1 = report["alignment"]["bar_one_audio_s"]
    assert bar1 <= 0
    flac = io.BytesIO(z.read("Mi Tema/stems/mix (original).flac"))
    x, sr = sf_.read(flac)
    lead = int(round(-bar1 * sr))
    assert np.abs(x[:lead]).max(initial=0.0) == 0.0
    readme = z.read("Mi Tema/LEEME.txt").decode()
    assert "compás 1" in readme and "126 BPM" in readme


def test_groove_apply_moves_notes(client: TestClient, wav_bytes: bytes, tmp_path: Path):
    job = client.post("/api/jobs", files={"file": ("t.wav", wav_bytes, "audio/wav")}).json()
    job = _wait(client, job["id"])
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    for i in range(16):  # straight 16ths of hats
        tr.append(mido.Message("note_on", note=42, velocity=90, time=0 if i == 0 else 60))
        tr.append(mido.Message("note_off", note=42, velocity=0, time=60))
    p = tmp_path / "hats.mid"
    mid.save(str(p))
    r = client.post(
        f"/api/jobs/{job['id']}/groove-apply",
        files={"file": ("hats.mid", p.read_bytes(), "audio/midi")},
        data={"amount": "1.0"},
    )
    assert r.status_code == 200 and r.content[:4] == b"MThd"
    bad = client.post(
        f"/api/jobs/{job['id']}/groove-apply",
        files={"file": ("x.mid", b"not midi", "audio/midi")},
    )
    assert bad.status_code == 400


def test_rejects_bad_uploads_and_deletes(client: TestClient):
    assert (
        client.post("/api/jobs", files={"file": ("a.txt", b"hi", "text/plain")}).status_code == 415
    )
    r = client.post("/api/jobs", files={"file": ("broken.wav", b"RIFFnope", "audio/wav")})
    job = _wait(client, r.json()["id"])
    assert job["status"] == "error" and job["error"]
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 204
    assert client.get(f"/api/jobs/{job['id']}").status_code == 404


def test_progress_reaches_the_separation_stage_first(tmp_path: Path):
    from decomposer.api.jobs import Job, JobStore, Worker

    seen: list[tuple[str, float]] = []
    store = JobStore(tmp_path)

    def runner(job, src, out, on_progress):
        for i, name in enumerate(["loudness", "separation", "drums", "grid"]):
            on_progress(name, i, 4)
            seen.append((store.get(job.id).stage or "", job.progress))
        on_progress("media", 1, 1)
        out.mkdir(parents=True)
        return {"tempo": {"bpm": {"value": 120.0}}, "source": {"duration_s": 3.0}}

    w = Worker(store, runner)
    store.save(Job(id="abc123", filename="x.wav", input_name="input.wav"))
    w.submit("abc123")
    w._run(w.q.get())  # run inline
    job = store.get("abc123")
    assert job.status == "done" and job.summary["bpm"] == 120.0 and job.duration_s == 3.0
    progress = [p for _, p in seen]
    assert progress == sorted(progress) and progress[-1] < 1.0
    assert np.isclose(job.progress, 1.0)


def test_annotations_become_golden_set_and_accuracy(client: TestClient, wav_bytes: bytes):
    import yaml

    job = client.post("/api/jobs", files={"file": ("Mi Tema.wav", wav_bytes, "audio/wav")}).json()
    job = _wait(client, job["id"])
    jid = job["id"]
    assert client.get(f"/api/jobs/{jid}/annotations").json()["claims"] == {}

    ann = {
        "genre": "tech house",
        "free_notes": "clap un pelo atrás",
        "claims": {
            "tempo.bpm": {"verdict": "ok", "claimed": "126"},
            "key": {"verdict": "wrong", "claimed": "G# major", "correction": "G# minor"},
            "groove.swing_16": {"verdict": "unsure", "claimed": "50", "note": "no lo tengo claro"},
            "sound.sidechain": {"verdict": "wrong", "claimed": "no", "correction": "sí, −6 dB"},
        },
    }
    saved = client.put(f"/api/jobs/{jid}/annotations", json=ann).json()
    assert saved["updated_at"] and saved["analyzers"]["drums"]
    bad = {"claims": {"nonsense.claim": {"verdict": "ok"}}}
    assert client.put(f"/api/jobs/{jid}/annotations", json=bad).status_code == 422

    g = yaml.safe_load(client.get(f"/api/jobs/{jid}/golden.yaml").text)
    assert g["file"] == "Mi Tema.wav" and g["genre"] == "tech house"
    assert g["bpm"] == 126 and g["key"] == "G# minor"
    assert "groove" not in g  # unsure is not ground truth
    assert "no lo tengo claro" in g["free_notes"]
    assert g["reviews"]["sound.sidechain"]["correction"] == "sí, −6 dB"

    s = client.get("/api/qa/summary").json()
    assert s["songs"] == 1 and s["reviewed"] == 4
    rows = {r["claim"]: r for r in s["by_claim"]}
    assert rows["tempo.bpm"]["accuracy"] == 1.0 and rows["key"]["accuracy"] == 0.0
    assert rows["groove.swing_16"]["accuracy"] is None

    z = zipfile.ZipFile(io.BytesIO(client.get("/api/qa/golden.zip").content))
    assert z.namelist() == [f"golden/annotations/Mi Tema [{jid[:6]}].yaml"]


def _sections_report(*secs, key="G# major"):
    return {
        "analyzers": {"grid": "1"},
        "key": {"key": {"value": key}},
        "arrangement": {
            "sections": [
                {"index": i, "label": lb, "start_bar": b} for i, (lb, b) in enumerate(secs)
            ]
        },
    }


def test_section_corrections_map_to_golden_bars(tmp_path):
    from decomposer.api import annotations as qa

    report = _sections_report(("intro", 0), ("drop", 16), ("drop", 32))
    ann = qa.Annotations(
        claims={
            "key": qa.ClaimReview(verdict="ok", claimed="G♯ mayor"),
            "arrangement.section:0": qa.ClaimReview(verdict="ok"),
            "arrangement.section:1": qa.ClaimReview(
                verdict="wrong", correction="groove, compás 17"
            ),
            "arrangement.section:2": qa.ClaimReview(verdict="wrong", correction="breakdown"),
        }
    )
    g = qa.golden("x.wav", qa.save(tmp_path, ann, report))
    assert g["key"] == "G# major"  # the value, not the label the UI showed
    assert g["sections"] == [
        {"bar": 1, "label": "intro"},
        {"bar": 17, "label": "groove"},
        {"bar": 33, "label": "breakdown"},
    ]


def test_reviews_follow_their_value_when_the_song_is_reanalyzed(tmp_path):
    from decomposer.api import annotations as qa

    old = _sections_report(("intro", 0), ("build", 24), ("drop", 32))
    ok = {"verdict": "ok"}
    claims = {"key": ok, "arrangement.section:1": ok, "arrangement.section:2": ok}
    qa.save(tmp_path, qa.Annotations(claims=claims), old)
    # The new version drops the build and changes its mind about the key.
    new = _sections_report(("intro", 0), ("drop", 32), key="G# minor")
    qa.reconcile(tmp_path, old, new)

    ann = qa.load(tmp_path)
    assert list(ann.claims) == ["arrangement.section:1"]  # the drop, at its new index
    assert ann.claims["arrangement.section:1"].value == {"label": "drop", "start_bar": 32}
    assert {a["claim"] for a in ann.archived} == {"key", "arrangement.section:1"}
    # The old "correct" still says what the key is, and does not vouch for the new one.
    assert qa.golden("x.wav", ann)["key"] == "G# major"
    assert {r["claim"] for r in qa.summary([ann])["by_claim"]} == {"arrangement.section"}
    # Saving from the UI, which does not know the archive, must not lose it.
    qa.save(tmp_path, qa.Annotations(claims=ann.claims), new)
    assert len(qa.load(tmp_path).archived) == 2


def test_other_sites_cannot_use_the_local_api(client: TestClient):
    evil = {"origin": "https://evil.example"}
    assert client.post("/api/jobs/abc/retry", headers=evil).status_code == 403
    assert client.get("/api/jobs", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/api/jobs", headers={"host": "192.168.1.20:8000"}).status_code == 200
    same = {"host": "localhost:8000", "origin": "http://localhost:8000"}
    assert client.post("/api/jobs/abc/retry", headers=same).status_code == 404


def test_a_failed_reanalysis_keeps_the_previous_report(tmp_path: Path):
    import json

    from decomposer.api.jobs import Job, JobStore, Worker

    store = JobStore(tmp_path)

    def boom(job, src, out, on_progress):
        out.mkdir(parents=True)
        raise RuntimeError("boom")

    w = Worker(store, boom)
    store.save(Job(id="abc123", filename="x.wav", input_name="input.wav"))
    store.out_dir("abc123").mkdir(parents=True)
    (store.out_dir("abc123") / "report.json").write_text(json.dumps({"old": 1}))
    w._run("abc123")
    job = store.get("abc123")
    assert job.status == "done" and "se conserva" in job.error
    assert json.loads((store.out_dir("abc123") / "report.json").read_text()) == {"old": 1}
    assert not (store.dir("abc123") / "out.new").exists()


def test_library_shows_the_shape_of_songs_analysed_before_it_existed(tmp_path):
    from decomposer.api.jobs import SHAPE_COLUMNS, SUMMARY_KEYS, Job, JobStore, song_shape

    bars = 300
    by_bar = {
        "drums": [0.5] * bars,
        "bass": [0.5] * bars,
        "vocals": [0.0] * bars,
        "other": [0.0] * bars,
    }
    report = {
        "arrangement": {"energy_curve": [0.2] * 150 + [1.0] * 150},
        "roles": {"by_bar": by_bar},
    }
    store = JobStore(tmp_path)
    store.save(Job("abc", "a.wav", "input.wav", status="done", summary={"bpm": 124.0}))
    store.out_dir("abc").mkdir(parents=True)
    (store.out_dir("abc") / "report.json").write_text(json.dumps(report))

    shape = store.complete_summary(store.get("abc")).public()["shape"]
    assert {len(v) for v in shape.values()} == {SHAPE_COLUMNS}
    assert shape["bass"][0] == 10 and shape["bass"][-1] == 50 and set(shape["vocals"]) == {0}
    assert store.get("abc").summary.keys() == set(SUMMARY_KEYS)  # kept, not read again each time
    assert song_shape({}) is None
    assert song_shape({"arrangement": {"energy_curve": [1.0]}, "roles": {"by_bar": {}}}) is None
