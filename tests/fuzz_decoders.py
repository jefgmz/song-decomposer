"""Damage real files at random and open them: `uv run python tests/fuzz_decoders.py [seconds] [seed]`.

Not part of pytest (it runs for as long as it is told). Each file is opened in a confined child process, as
the app does. A clean refusal is fine; a crash, a hang, or an exception the app does not expect is a finding,
and its file is kept.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import mido
import numpy as np
import soundfile as sf

HANG_S = 60


def seeds(folder: Path) -> list[Path]:
    t = np.arange(44100 // 2) / 44100
    x = 0.3 * np.stack([np.sin(2 * np.pi * 220 * t), np.sin(2 * np.pi * 330 * t)], axis=1)
    out = []
    for name, sub in [
        ("a.wav", "PCM_16"), ("b.wav", "PCM_24"), ("c.wav", "FLOAT"), ("d.wav", "MS_ADPCM"),
        ("a.aiff", "PCM_16"), ("a.flac", "PCM_16"), ("a.ogg", "VORBIS"), ("a.mp3", "MPEG_LAYER_III"),
    ]:  # fmt: skip
        sf.write(folder / name, x, 44100, subtype=sub)
        out.append(folder / name)
    if Path("/usr/bin/afconvert").exists():
        m4a = folder / "a.m4a"
        cmd = ["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", str(folder / "a.wav"), str(m4a)]
        subprocess.run(cmd, check=True)
        out.append(m4a)
    midi = mido.MidiFile()
    track = mido.MidiTrack()
    midi.tracks.append(track)
    for i in range(64):
        track.append(mido.Message("note_on", note=36 + i % 12, velocity=90, time=60))
        track.append(mido.Message("note_off", note=36 + i % 12, time=60))
    midi.save(folder / "a.mid")
    return [*out, folder / "a.mid"]


def damage(data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.choice((1, 2, 4, 16, 64))):
        if len(b) < 16:
            break
        # Headers are where the lengths live: hit them more than the sound.
        at = rng.randrange(min(len(b), rng.choice((64, 256, len(b)))))
        kind = rng.randrange(5)
        if kind == 0:
            b[at] = rng.randrange(256)
        elif kind == 1:
            b[at : at + 4] = rng.choice(
                (b"\xff\xff\xff\xff", b"\0\0\0\0", b"\x7f\xff\xff\xff", b"\xff\xff\xff\x7f")
            )
        elif kind == 2:
            del b[at : at + rng.randrange(1, 64)]
        elif kind == 3:
            b[at:at] = b[at : at + rng.randrange(1, 256)]
        else:
            b = b[: max(16, at)]
    return bytes(b)


def opener(conn, folder: Path) -> None:
    from decomposer.audio import UnsupportedAudio, load_audio
    from decomposer.core import sandbox
    from decomposer.exporters.midi import apply_groove
    from decomposer.pipeline import load_groove

    # Any analysis of the library lends its groove to the MIDI part.
    grooves = sorted(Path(__file__).parents[1].glob("data/jobs/*/out/groove.json"))
    template = load_groove(grooves[0]) if grooves else None
    os.chdir(folder)
    os.environ["TMPDIR"] = tempfile.tempdir = str(folder)
    sandbox.confine(read=[folder], write=[folder])
    while (name := conn.recv()) is not None:
        try:
            if name.endswith(".mid"):
                if template is not None:
                    apply_groove(folder / name, template, folder / "moved.mid")
            else:
                load_audio(folder / name)
            conn.send("opened")
        except (UnsupportedAudio, MemoryError) as e:
            conn.send(f"refused ({type(e).__name__})")
        except (OSError, ArithmeticError, ValueError, EOFError, LookupError, TypeError) as e:
            # What the app turns into "not a valid MIDI". For audio it should have been UnsupportedAudio.
            conn.send("refused (MIDI)" if name.endswith(".mid") else f"UNEXPECTED {e!r}")
        except Exception as e:
            conn.send(f"UNEXPECTED {e!r}")


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 45
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rng = random.Random(seed)
    folder = Path(tempfile.mkdtemp(prefix="fuzz-")).resolve()
    kept = Path("fuzz-findings")
    originals = [(p.suffix, p.read_bytes()) for p in seeds(folder)]
    counts: Counter[str] = Counter()
    ctx = mp.get_context("spawn")
    child = conn = None
    end, i = time.monotonic() + seconds, 0
    while time.monotonic() < end:
        if child is None:
            conn, theirs = ctx.Pipe()
            child = ctx.Process(target=opener, args=(theirs, folder), daemon=True)
            child.start()
            theirs.close()
        ext, data = originals[i % len(originals)]
        i += 1
        name = f"input{ext}"
        (folder / name).write_bytes(damage(data, rng))
        try:
            conn.send(name)
            result = conn.recv() if conn.poll(HANG_S) else "HANG"
        except (EOFError, BrokenPipeError):
            child.join()
            result = f"CRASH {child.exitcode}"
        counts[f"{ext} {result[:90]}"] += 1
        if result.startswith(("UNEXPECTED", "CRASH", "HANG")):
            kept.mkdir(exist_ok=True)
            shutil.copy(folder / name, kept / f"{seed}-{i}{ext}")
            if not result.startswith("UNEXPECTED"):
                child.kill()
                child = None
    if child is not None:
        child.kill()
    shutil.rmtree(folder)
    print(f"{i} files, seed {seed}")
    for what, n in sorted(counts.items()):
        print(f"{n:6} {what}")
    return int(any(w in k for k in counts for w in ("UNEXPECTED", "CRASH", "HANG")))


if __name__ == "__main__":
    sys.exit(main())
