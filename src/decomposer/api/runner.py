"""One analysis, one process.

Demucs and the arrays of a song take gigabytes that Python and PyTorch do not give back, and after a few
songs the machine swaps. A child process returns everything when it ends, and if a file kills it (out of
memory) the app survives and can say so. The child is also confined (core/sandbox.py): it opens files that come
from anywhere, and needs neither the network nor the rest of the disk.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from decomposer import i18n
from decomposer.api.jobs import Job, both, read_report
from decomposer.core import sandbox, weights

log = logging.getLogger(__name__)

# A 6 minute song takes 6 minutes on a CPU; the longest allowed, 20. Beyond this something hangs.
TIMEOUT_S = 45 * 60


class Cancelled(Exception):
    pass


class AnalysisFailed(Exception):
    """The child reported an error already worded for the user, in every language ({"en": ..., "es": ...})."""

    def __init__(self, texts: dict[str, str]) -> None:
        super().__init__(texts.get("en") or next(iter(texts.values()), ""))
        self.texts = texts

    def text(self) -> str:
        return self.texts.get(i18n.current()) or str(self)


def _child(
    conn: Connection,
    src: Path,
    name: str,
    out: Path,
    separator: str,
    cache_dir: Path,
    models: list[Path],
) -> None:
    # Absolute paths: the process moves to its own folder, since it will not be able to read the current one.
    src, out, cache_dir = src.resolve(), out.resolve(), cache_dir.resolve()
    tmp = out.parent / "tmp"
    for d in (out, tmp, cache_dir):
        d.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = tempfile.tempdir = str(tmp)
    os.chdir(tmp)
    os.environ["NUMBA_CACHE_DIR"] = str(cache_dir / "numba")
    if sandbox.enabled():
        try:
            sandbox.confine(read=[src, *models], write=[out, tmp, cache_dir])
        except sandbox.CannotConfine as e:
            conn.send(("unconfined", str(e)))

    from decomposer.api.jobs import friendly_error
    from decomposer.audio import load_audio
    from decomposer.pipeline import analyze_audio

    try:
        audio = load_audio(src)
        conn.send(("duration", round(audio.duration, 3)))
        analyze_audio(
            audio,
            name,
            out,
            separator=separator,  # type: ignore[arg-type]
            on_progress=lambda *a: conn.send(("progress", a)),
            media=True,
            cache_dir=cache_dir,
            langs=i18n.LANGS,
        )
        conn.send(("done", None))
    except Exception as e:
        import traceback

        traceback.print_exc()
        failure = e
        conn.send(("error", both(lambda: friendly_error(failure))))


def run_isolated(
    job: Job,
    src: Path,
    out: Path,
    on_progress: Callable[[str, int, int], None],
    separator: str,
    cache_dir: Path,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    try:
        models = weights.fetch(demucs=separator != "hpss")
    except Exception as e:  # no network the first time: the analyzers say what they miss
        log.warning("models not downloaded: %s", e)
        models = []
    ctx = mp.get_context("spawn")  # fork is unsafe with threads and the GPU
    ours, theirs = ctx.Pipe(duplex=False)
    child = ctx.Process(
        target=_child,
        args=(theirs, src, job.filename, out, separator, cache_dir, models),
        daemon=True,
    )
    child.start()
    theirs.close()  # so recv() ends when the child dies
    outcome: tuple[str, Any] | None = None
    try:
        deadline = time.monotonic() + TIMEOUT_S
        while outcome is None:
            if not ours.poll(0.5):
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                if time.monotonic() > deadline:
                    raise AnalysisFailed(
                        both(
                            lambda: i18n.t(
                                "The analysis took too long and was stopped. Try another file.",
                                "El análisis tardó demasiado y se detuvo. Prueba con otro archivo.",
                            )
                        )
                    )
                continue
            kind, value = ours.recv()
            if kind == "progress":
                on_progress(*value)
            elif kind == "duration":
                job.duration_s = value  # lets the progress bar estimate stage times
            elif kind == "unconfined":
                log.warning("analysis running without its sandbox: %s", value)
            else:
                outcome = (kind, value)
    except EOFError:
        pass
    finally:
        if outcome is not None:
            child.join(timeout=30)
        if child.is_alive():
            child.kill()
        child.join()
        ours.close()
        shutil.rmtree(out.parent / "tmp", ignore_errors=True)
    if outcome is None:
        raise MemoryError(f"analysis process ended with code {child.exitcode}")
    if outcome[0] == "error":
        raise AnalysisFailed(outcome[1])
    report = read_report(out)
    if report is None:
        raise RuntimeError("the analysis wrote no report")
    return report
