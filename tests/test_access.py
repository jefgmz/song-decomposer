"""Opened to the network, the app asks for its key (api/access.py)."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from decomposer.api import access  # noqa: E402
from decomposer.api.access import Access, key_from_env, new_key  # noqa: E402
from decomposer.api.app import Settings, create_app  # noqa: E402

KEY = "ABCD-EFGH-2345"


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, separator="hpss", web_dir=None, access_key=KEY)
    with TestClient(create_app(settings, start_worker=False), base_url="http://10.0.0.5:8000") as c:
        yield c


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/jobs"),
        ("POST", "/api/jobs"),
        ("GET", "/api/jobs/abc/files/stems/mix.mp3"),
        ("GET", "/api/jobs/abc/bundle.zip"),
        ("DELETE", "/api/jobs/abc"),
        ("GET", "/api/qa/golden.zip"),
        ("GET", "/api/access/../jobs"),
        ("GET", "/api/no-such-thing"),
    ],
)
def test_without_the_key_nothing_answers(client, method, path):
    assert client.request(method, path).status_code == 401


def test_health_only_says_that_it_is_locked(client):
    assert client.get("/api/health").json() == {"locked": True}


def test_the_key_opens_it_once_and_for_all(client):
    r = client.post("/api/access", json={"key": "abcd efgh2345"})  # as typed on a phone
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert KEY.lower() not in cookie
    assert client.get("/api/jobs").status_code == 200
    assert "version" in client.get("/api/health").json()


def test_guessing_gets_slow(client):
    for _ in range(access.TRIES):
        assert client.post("/api/access", json={"key": new_key()}).status_code == 401
    assert client.post("/api/access", json={"key": KEY}).status_code == 429


def test_sessions_cannot_be_made_up_or_stretched(client):
    good = Access(KEY).session()
    expires, mac = good.split(".")
    bad = [
        "", ".", "x", expires, f"{int(expires) + 1}.{mac}", f"{expires}.{'0' * 64}",
        f"{expires}.é", Access("OTHER-KEY-2345").session(), f"²{expires}.{mac}",
    ]  # fmt: skip
    assert Access(KEY).valid(good)
    assert not any(Access(KEY).valid(b) for b in bad)


def test_sessions_end(monkeypatch):
    a = Access(KEY)
    session = a.session()
    now = access.time.time()
    monkeypatch.setattr(access.time, "time", lambda: now + access.SESSION_S + 1)
    assert not a.valid(session)


def test_a_weak_key_is_refused(monkeypatch):
    monkeypatch.setenv("DECOMPOSER_ACCESS_KEY", "house")
    with pytest.raises(ValueError):
        key_from_env()


def test_the_key_is_not_in_the_settings_text():
    assert KEY not in repr(Settings(access_key=KEY))


def test_opening_to_the_network_always_has_a_key(monkeypatch, tmp_path):
    import uvicorn
    from typer.testing import CliRunner

    from decomposer.cli import app

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda a, **k: seen.update(settings=a.state.settings))
    monkeypatch.delenv("DECOMPOSER_PUBLISHED_LOCALLY", raising=False)

    def serve(host: str, data: str = "a"):
        r = CliRunner().invoke(
            app, ["serve", "--host", host, "--no-open", "--data", str(tmp_path / (host + data))]
        )
        assert r.exit_code == 0, r.output
        return seen["settings"].access_key, r.output

    assert serve("127.0.0.1")[0] is None
    key, output = serve("0.0.0.0")
    assert key and key in output
    assert serve("0.0.0.0", "b")[0] != key
