"""The process that opens the user's files can do nothing else (core/sandbox.py)."""

import json
import os
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from decomposer.core import sandbox

pytestmark = pytest.mark.skipif(
    sys.platform not in ("darwin", "linux"), reason="no sandbox on this system"
)

ATTACK = """
import json, os, signal, socket, subprocess, sys
from pathlib import Path
from decomposer.audio import load_audio
from decomposer.core import sandbox
job, other, port, parent = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
os.chdir(job)
os.environ["TMPDIR"] = str(job / "out")
try:
    sandbox.confine(read=[job / "input.wav"], write=[job / "out"])
except sandbox.CannotConfine as e:
    print(json.dumps({"cannot": str(e)}))
    sys.exit()

def allowed(f):
    try:
        f()
        return True
    except OSError:
        return False

def run(*cmd):
    return lambda: subprocess.run(cmd, check=True, capture_output=True)

print(json.dumps({
    "own song": allowed(lambda: load_audio(job / "input.wav")),
    "own results": allowed(lambda: (job / "out" / "r.json").write_text("{}")),
    "own song, writing": allowed(lambda: (job / "input.wav").open("ab")),
    "other song": allowed(lambda: (other / "input.wav").read_bytes()),
    "other song, writing": allowed(lambda: (other / "x").write_text("x")),
    "home": allowed(lambda: list(Path.home().iterdir())),
    "network": allowed(lambda: socket.create_connection(("127.0.0.1", port), 2)),
    "shell": allowed(run("/bin/sh", "-c", "true")),
    "kill the app": allowed(lambda: os.kill(parent, 0)),
}))
"""


@pytest.fixture(scope="module")
def attack(tmp_path_factory):
    # Not under the test folder: on Linux nothing but what is named may be read.
    root = tmp_path_factory.mktemp("lib")
    for name in ("mine", "theirs"):
        (root / name / "out").mkdir(parents=True)
        sf.write(root / name / "input.wav", np.zeros(8000), 8000)
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        args = [str(root / "mine"), str(root / "theirs"), str(port), str(os.getpid())]
        run = subprocess.run(
            [sys.executable, "-c", textwrap.dedent(ATTACK), *args], capture_output=True, text=True
        )
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    if "cannot" in result:
        pytest.skip(result["cannot"])
    return result


def test_it_can_do_its_job(attack):
    assert attack["own song"] and attack["own results"]


@pytest.mark.parametrize(
    "what",
    ["own song, writing", "other song", "other song, writing", "home", "network"],
)
def test_it_can_do_nothing_else(attack, what):
    assert not attack[what]


@pytest.mark.skipif(sys.platform != "darwin", reason="Docker isolates processes on its own")
@pytest.mark.parametrize("what", ["shell", "kill the app"])
def test_it_cannot_reach_other_programs(attack, what):
    assert not attack[what]


@pytest.mark.skipif(not Path("/usr/bin/afconvert").exists(), reason="macOS")
def test_m4a_still_opens_inside(tmp_path):
    wav, m4a = tmp_path / "a.wav", tmp_path / "input.m4a"
    sf.write(wav, 0.1 * np.sin(np.arange(44100) / 20), 44100)
    subprocess.run(
        ["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", str(wav), str(m4a)], check=True
    )
    (tmp_path / "out").mkdir()
    code = f"""
import os, tempfile
from pathlib import Path
from decomposer.audio import load_audio
from decomposer.core import sandbox
job = Path({str(tmp_path)!r})
os.chdir(job / "out")
tempfile.tempdir = os.environ["TMPDIR"] = str(job / "out")
sandbox.confine(read=[job / "input.m4a"], write=[job / "out"])
print(round(load_audio(job / "input.m4a").duration))
"""
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert run.stdout.strip() == "1", run.stderr


@pytest.mark.skipif(sys.platform != "darwin", reason="Seatbelt profiles are macOS only")
def test_a_path_cannot_add_rules():
    evil = Path('/tmp/a") (allow default) ("')
    assert '(subpath "/private/tmp/a\\") (allow default) (\\"")' in sandbox.seatbelt_profile(
        [evil], []
    ).replace('"/tmp', '"/private/tmp')
    with pytest.raises(sandbox.CannotConfine):
        sandbox.seatbelt_profile([Path("/tmp/a\nb")], [])
