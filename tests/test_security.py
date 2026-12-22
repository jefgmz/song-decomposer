"""What must keep holding for docs/adr/0005-security.md."""

import http.server
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path

import mido
import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from decomposer.api.app import Settings, clean_name, create_app  # noqa: E402
from decomposer.audio import UnsupportedAudio, load_audio  # noqa: E402


@pytest.fixture
def client(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html>ui</html>")
    (tmp_path / "secret.txt").write_text("secret")
    app = create_app(
        Settings(data_dir=tmp_path / "data", separator="hpss", web_dir=web, max_upload_mb=1),
        start_worker=False,
    )
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},  # sandboxed iframe
        {"origin": "http://localhost:3000"},  # another local app
        {"sec-fetch-site": "cross-site"},  # <form>, <img>, <audio>
        {"sec-fetch-site": "same-site"},
        {"host": "evil.example"},  # DNS rebinding
        {"host": "localhost.evil.example"},
        {"host": "evil.localhost"},
        {"host": ""},
    ],
)
def test_other_sites_can_neither_read_nor_write(client, headers):
    assert client.get("/api/jobs", headers=headers).status_code == 403
    assert client.post("/api/jobs/abc/retry", headers=headers).status_code == 403


def test_own_page_and_command_line_can(client):
    own = {"origin": "http://localhost:8000", "sec-fetch-site": "same-origin"}
    assert client.get("/api/jobs", headers=own).status_code == 200
    assert client.get("/api/jobs").status_code == 200
    # A link from another site may open the page itself, not its data.
    assert client.get("/", headers={"sec-fetch-site": "cross-site"}).status_code == 200


def test_every_response_carries_the_headers(client):
    for path in ("/", "/api/jobs", "/api/jobs/nope", "/api/nope"):
        h = client.get(path).headers
        assert "script-src 'self'" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"
    assert client.get("/api/jobs", headers={"host": "x"}).headers["x-frame-options"] == "DENY"
    assert "swagger" not in client.get("/docs").text.lower()


def test_big_bodies_stop_early_with_or_without_a_declared_size(client):
    assert client.post("/api/jobs", files={"file": ("a.wav", b"0" * (3 << 20))}).status_code == 413
    sent = 0

    def chunks():
        nonlocal sent
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\n'
        for _ in range(200):
            sent += 1
            yield b"0" * (1 << 18)
        yield b"\r\n--x--\r\n"

    r = client.post(
        "/api/jobs", content=chunks(), headers={"content-type": "multipart/form-data; boundary=x"}
    )
    assert r.status_code == 413
    assert client.app.state.store.list() == []


def test_paths_do_not_escape(client):
    for path in (
        "/api/jobs/..%2f..%2fsecret/report",
        "/..%2fsecret.txt",
        "/%2e%2e/secret.txt",
        "//etc/passwd",
    ):
        assert "secret" not in client.get(path).text and "root:" not in client.get(path).text


def test_names_are_harmless_everywhere():
    assert clean_name("../../etc/pass\x00wd\r\nX: 1.wav") == "passwdX: 1.wav"
    assert clean_name("C:\\music\\tema.wav") == "tema.wav"
    assert clean_name("..wav") == "wav" and clean_name("\u202egpj.wav") == "gpj.wav"
    assert len(clean_name("a" * 500 + ".wav")) == 124


def test_the_library_is_private_and_nothing_of_the_user_is_touched(tmp_path):
    home = tmp_path / "Music"
    (home / "tmp").mkdir(parents=True)
    (home / "tmp" / "mine.txt").write_text("keep")
    home.chmod(0o755)
    with TestClient(create_app(Settings(data_dir=home, web_dir=None), start_worker=False)):
        pass
    assert (home / "tmp" / "mine.txt").read_text() == "keep"
    assert stat.S_IMODE(home.stat().st_mode) == 0o755
    assert stat.S_IMODE((home / "jobs").stat().st_mode) == 0o700


def test_impossible_paths_and_numbers_are_not_errors(client):
    from decomposer.api.annotations import Annotations, golden
    from decomposer.api.jobs import Job

    client.app.state.store.save(Job("abc1", "x.wav", "input.wav"))
    assert client.get("/api/jobs/abc1/files/%00").status_code == 404
    assert client.get("/%00").status_code == 200  # the UI
    value = {"label": "drop", "start_bar": 0}
    review = {"verdict": "wrong", "correction": "drop, compás ²", "value": value}
    ann = Annotations(claims={"arrangement.section:0": review, "arrangement.section:²": review})
    golden("x.wav", ann)


def test_only_songs_may_be_large(client):
    r = client.post("/api/jobs/abc1/groove-apply", files={"file": ("a.mid", b"0" * (5 << 20))})
    assert r.status_code == 413


@pytest.mark.parametrize("sr, channels", [(4_000_037, 1), (44_100, 8), (100, 1)])
def test_a_tiny_file_cannot_ask_for_gigabytes(tmp_path, sr, channels):
    sf.write(str(tmp_path / "a.wav"), np.zeros((64, channels)), sr)
    with pytest.raises(UnsupportedAudio):
        load_audio(tmp_path / "a.wav")


@pytest.mark.skipif(not Path("/usr/bin/afconvert").exists(), reason="macOS only")
def test_a_long_m4a_does_not_fill_the_disk(tmp_path, monkeypatch):
    from decomposer import audio

    sf.write(str(tmp_path / "a.wav"), np.zeros(44100 * 300, np.int16), 44100)
    cmd = [
        "/usr/bin/afconvert",
        "-f",
        "m4af",
        "-d",
        "aac",
        str(tmp_path / "a.wav"),
        str(tmp_path / "a.m4a"),
    ]
    subprocess.run(cmd, check=True)
    monkeypatch.setenv("DECOMPOSER_MAX_MINUTES", "0.1")
    monkeypatch.setattr(audio.shutil, "which", lambda _: None)
    biggest = []
    real = subprocess.run

    def spy(cmd, **kw):
        try:
            return real(cmd, **kw)
        finally:
            biggest.append(Path(cmd[-1]).stat().st_size)

    monkeypatch.setattr(audio.subprocess, "run", spy)
    with pytest.raises(UnsupportedAudio):
        load_audio(tmp_path / "a.m4a")
    assert biggest[0] <= 11 * 44100 * 8 + 4096  # 5 minutes would be 105 MB


def test_a_running_analysis_can_be_cancelled(tmp_path, monkeypatch):
    from decomposer.api import runner
    from decomposer.api.jobs import Job, JobStore, Worker

    monkeypatch.setattr(runner, "_child", _hangs)
    store, cancel = JobStore(tmp_path), threading.Event()
    store.save(Job("abc1", "x.wav", "input.wav"))
    w = Worker(
        store,
        lambda j, s, o, p: runner.run_isolated(j, s, o, p, "hpss", tmp_path, cancel),
        cancel=cancel,
    )
    t = threading.Thread(target=w._run, args=("abc1",))
    t.start()
    while w.current != "abc1":
        time.sleep(0.01)
    assert not w.cancel_if_running("other") and w.cancel_if_running("abc1")
    t.join(timeout=20)
    assert not t.is_alive() and store.get("abc1") is None


def _hangs(*args):
    time.sleep(600)


class _Trap(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        self.send_error(404)

    def log_message(self, *a):
        pass


def test_a_playlist_dressed_as_audio_opens_nothing(tmp_path):
    """ffmpeg would follow it: local files, or requests from the user's machine."""
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Trap)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/x.ts"
    try:
        for name, text in {
            "hls.m4a": f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{url}\n#EXT-X-ENDLIST\n",
            "concat.aac": f"ffconcat version 1.0\nfile '{url}'\n",
        }.items():
            (tmp_path / name).write_text(text)
            with pytest.raises(UnsupportedAudio) as e:
                load_audio(tmp_path / name)
            assert str(tmp_path) not in str(e.value)
    finally:
        srv.shutdown()
    assert _Trap.hits == 0


@pytest.mark.parametrize("ext", ["m4a", "aac"])
def test_real_aac_still_loads(tmp_path, ext):
    t = np.arange(44100) / 44100
    sf.write(str(tmp_path / "a.wav"), 0.5 * np.sin(2 * np.pi * 440 * t), 44100)
    out = tmp_path / f"a.{ext}"
    if Path("/usr/bin/afconvert").exists():
        kind = ["-f", "m4af" if ext == "m4a" else "adts", "-d", "aac"]
        subprocess.run(["/usr/bin/afconvert", *kind, str(tmp_path / "a.wav"), str(out)], check=True)
    elif shutil.which("ffmpeg"):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(tmp_path / "a.wav"), str(out)], check=True
        )
    else:
        pytest.skip("nothing here can make an AAC file")
    a = load_audio(out)
    assert a.sr == 44100 and 0.9 < a.duration < 1.2 and 0.3 < np.abs(a.samples).max() < 0.7


@pytest.mark.parametrize("spread", [False, True])
def test_a_dense_midi_does_not_hang_the_groove(tmp_path, spread):
    from decomposer.analyzers.groove import GrooveTemplate
    from decomposer.exporters.midi import apply_groove

    tpl = GrooveTemplate(
        steps_per_beat=4, beats_per_bar=4, offsets_beats=[0.0] * 16, velocities=[1.0] * 16,
        has_data=[True] * 16, reference_bpm=120,
    )  # fmt: skip
    mid, tr = mido.MidiFile(), mido.MidiTrack()
    mid.tracks.append(tr)
    for i in range(40_000):  # one pitch, or every channel and pitch: each was quadratic once
        at = {"note": i % 128, "channel": i // 128 % 16} if spread else {"note": 60}
        tr.append(mido.Message("note_on", velocity=90, time=1, **at))
        tr.append(mido.Message("note_off", time=1, **at))
    mid.save(str(tmp_path / "in.mid"))
    t = time.monotonic()
    apply_groove(Path(tmp_path / "in.mid"), tpl, tmp_path / "out.mid")
    assert time.monotonic() - t < 6


def test_two_apps_cannot_share_a_library(tmp_path, monkeypatch):
    from decomposer.api import lock

    monkeypatch.setattr(lock, "BEAT_S", 0.1)
    monkeypatch.setattr(lock, "STALE_S", 0.8)
    first, second = lock.LibraryLock(tmp_path), lock.LibraryLock(tmp_path)
    first.acquire()
    with pytest.raises(lock.LibraryInUse):
        second.acquire()
    first.release()
    second.acquire()  # at once: the first one closed properly
    second._stop.set()  # killed: the file stays but nobody refreshes it
    time.sleep(0.2)
    third = lock.LibraryLock(tmp_path)
    third.acquire()
    third.release()
    assert list(tmp_path.iterdir()) == []
