"""Analysis jobs on the local filesystem, and the single worker that runs them.

Layout (DATA/jobs/<id>/): input.<ext>, job.json, out/ (report + artifacts). The id is the first 12 hex
of the upload's sha256, so the same file uploaded twice is the same job.

One worker thread: Demucs already uses every core (or the GPU), so running two analyses at once only
makes both slower. The SaaS swaps this for a queue + GPU workers without touching the analyzers
(ADR-0004).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

from decomposer import i18n
from decomposer.api import annotations

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
SUMMARY_KEYS = ("bpm", "key", "camelot", "pattern", "lufs", "shape")
JobStatus = Literal["queued", "running", "done", "error"]

# job.json keeps the stage's name; the API words it in the language of each request (Job.public).
STAGES: dict[str, tuple[str, str]] = {
    "prepare": ("Preparing the audio", "Preparando el audio"),
    "loudness": ("Measuring loudness", "Midiendo loudness"),
    "separation": ("Separating stems", "Separando stems"),
    "key": ("Finding the key", "Buscando la tonalidad"),
    "drums": ("Detecting the drums", "Detectando la batería"),
    "beats": ("Following the beat", "Siguiendo el pulso"),
    "grid": ("Working out tempo and bars", "Calculando tempo y compases"),
    "voices": ("Separating clap and percussion", "Separando clap y percusión"),
    "groove": ("Measuring groove and swing", "Midiendo groove y swing"),
    "patterns": ("Recognising patterns", "Reconociendo patrones"),
    "pocket": ("Measuring the bass/kick pocket", "Midiendo el pocket bajo/kick"),
    "arrangement": ("Reading the arrangement", "Leyendo el arreglo"),
    "roles": ("Roles in the mix", "Roles en la mezcla"),
    "sound": ("Sound aesthetics", "Estética de sonido"),
    "bassline": ("Transcribing the bass", "Transcribiendo el bajo"),
    "media": ("Exporting stems and MIDI", "Exportando stems y MIDI"),
}


def stage_text(stage: str | None) -> str | None:
    """A stage name in the current language; text stored by older versions is shown as it is."""
    if stage is None or stage not in STAGES:
        return stage
    return i18n.pick(*STAGES[stage])


def both(text: Callable[[], str]) -> dict[str, str]:
    """A message in every language, for what is written once and read later in any of them."""
    out = {}
    for lang in i18n.LANGS:
        with i18n.use(lang):
            out[lang] = text()
    return out


# Relative cost of each stage, for a progress bar that moves at a steady pace. Separation dominates
# (Demucs: ~50 s on Apple GPU, 3-4 min on CPU for a 6-min track); media encodes five MP3s.
STAGE_WEIGHT: dict[str, float] = {
    "separation": 12.0,
    "drums": 3.0,
    "voices": 2.0,
    "media": 3.0,
    "bassline": 2.0,
}


# Starting guesses (s of work per s of audio) until the first job on this machine is measured.
DEFAULT_RATE: dict[str, float] = {
    "separation": 0.15,
    "drums": 0.04,
    "voices": 0.02,
    "media": 0.04,
    "bassline": 0.02,
}
OTHER_STAGE_S = 1.5


class _Progress:
    """Weighted stage progress, interpolated in time inside a stage from its expected duration."""

    def __init__(self, job: Job, rates: dict[str, float]) -> None:
        self.job, self.rates = job, rates
        self.total = 1.0
        self.done = 0.0
        self.weight = 0.0
        self.name: str | None = None
        self.t_start = time.monotonic()
        self.measured: dict[str, float] = {}

    def _expected(self, name: str) -> float:
        dur = self.job.duration_s or 300.0
        return max(0.5, self.rates[name] * dur) if name in self.rates else OTHER_STAGE_S

    def stage(self, name: str, index: int, n: int) -> None:
        now = time.monotonic()
        if self.name is not None:
            self.measured[self.name] = now - self.t_start
            self.done += self.weight
        if index == 0 and name != "media":
            # The plan length is known on the first call: unit stages, plus the extra cost of
            # the heavy ones, plus the media export that follows the plan.
            extra = sum(w - 1.0 for k, w in STAGE_WEIGHT.items() if k != "media")
            self.total = n + extra + STAGE_WEIGHT["media"]
        self.name, self.weight, self.t_start = name, STAGE_WEIGHT.get(name, 1.0), now
        self.job.stage = name
        self.tick()

    def tick(self) -> None:
        if self.name is None:
            return
        frac = min(0.95, (time.monotonic() - self.t_start) / self._expected(self.name))
        p = (self.done + self.weight * frac) / self.total
        self.job.progress = round(min(0.99, max(self.job.progress, p)), 3)

    def learn(self) -> None:
        if self.name is not None:
            self.measured[self.name] = time.monotonic() - self.t_start
        dur = self.job.duration_s
        if not dur:
            return
        for k in self.rates:
            # Cache hits take ~0 s: learning from them would make the next real run look stuck.
            if k in self.measured and self.measured[k] > 1.0:
                self.rates[k] = 0.5 * self.rates[k] + 0.5 * self.measured[k] / dur


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Job:
    id: str
    filename: str
    input_name: str
    status: JobStatus = "queued"
    stage: str | None = None
    progress: float = 0.0
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None
    error: str | None = None  # in the language current when it happened; errors has every language
    errors: dict[str, str] = field(default_factory=dict)
    duration_s: float | None = None
    attempts: int = 0  # runs started and not finished (the process died)
    summary: dict[str, Any] = field(default_factory=dict)  # SUMMARY_KEYS

    def set_error(self, text: Callable[[], str] | None) -> None:
        """text() words the error in the current language; it is kept in every language."""
        self.errors = both(text) if text is not None else {}
        self.error = self.errors.get(i18n.current()) if text is not None else None

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("input_name")
        d.pop("attempts")
        errors = d.pop("errors")
        if d["error"] is not None:
            d["error"] = errors.get(i18n.current(), d["error"])
        d["stage"] = stage_text(d["stage"])
        summary = d.pop("summary")
        for k in SUMMARY_KEYS:
            d[k] = summary.get(k)
        return d


def read_report(out: Path, lang: str = "en") -> dict[str, Any] | None:
    """The report in that language; an analysis made before reports were bilingual has only report.json."""
    for name in (i18n.report_name(lang), "report.json"):
        try:
            return json.loads((out / name).read_text())
        except (OSError, ValueError):
            continue
    return None


SHAPE_COLUMNS = 120
STEMS = ("drums", "bass", "vocals", "other")


def song_shape(report: dict[str, Any]) -> dict[str, list[int]] | None:
    """The song at a glance, for the library: how loud each stem is along it, in 0-100 per column.

    A column holds the energy of its bars, split between the stems by what each one adds to the mix.
    """
    energy = (report.get("arrangement") or {}).get("energy_curve") or []
    share = (report.get("roles") or {}).get("by_bar") or {}
    n = min([len(energy), *(len(share.get(s) or []) for s in STEMS)])
    if n == 0:
        return None
    columns = min(n, SHAPE_COLUMNS)
    edges = [round(i * n / columns) for i in range(columns + 1)]

    def column(stem: str, a: int, b: int) -> int:
        return round(100 * sum(energy[i] * share[stem][i] for i in range(a, b)) / (b - a))

    return {s: [column(s, a, b) for a, b in pairwise(edges)] for s in STEMS}


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    def val(*path: str) -> Any:
        cur: Any = report
        for p in path:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(p)
        return cur

    best = val("patterns", "best") or {}
    return {
        "bpm": val("tempo", "bpm", "value"),
        "key": val("key", "key", "value"),
        "camelot": val("key", "camelot"),
        "pattern": best.get("note") or best.get("value"),
        "lufs": val("loudness", "integrated_lufs", "value"),
        "shape": song_shape(report),
    }


class JobStore:
    def __init__(self, root: Path) -> None:
        self.root = root / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def dir(self, job_id: str) -> Path:
        return self.root / job_id

    def out_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "out"

    def input_path(self, job: Job) -> Path:
        return self.dir(job.id) / job.input_name

    def get(self, job_id: str) -> Job | None:
        if not job_id.isalnum():
            return None
        f = self.dir(job_id) / "job.json"
        if not f.exists():
            return None
        try:
            return Job(**json.loads(f.read_text()))
        except (json.JSONDecodeError, TypeError):
            log.warning("unreadable job file %s", f)
            return None

    def save(self, job: Job) -> None:
        d = self.dir(job.id)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "job.json.tmp"
        with self._lock:
            tmp.write_text(json.dumps(asdict(job), ensure_ascii=False, indent=1, allow_nan=False))
            os.replace(tmp, d / "job.json")

    def list(self) -> list[Job]:
        jobs = [j for p in self.root.iterdir() if p.is_dir() and (j := self.get(p.name))]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)

    def complete_summary(self, job: Job) -> Job:
        """Songs analysed by an older version have no value for what the library shows since then."""
        if job.status == "done" and not job.summary.keys() >= set(SUMMARY_KEYS):
            report = read_report(self.out_dir(job.id))
            if report is not None:
                job.summary = dict.fromkeys(SUMMARY_KEYS) | summarize(report)
                self.save(job)
        return job

    def delete(self, job_id: str) -> bool:
        if self.get(job_id) is None:
            return False
        shutil.rmtree(self.dir(job_id), ignore_errors=True)
        return True


Runner = Callable[[Job, Path, Path, Callable[[str, int, int], None]], dict[str, Any]]


class Worker:
    """Runs queued jobs one at a time in a daemon thread."""

    def __init__(
        self,
        store: JobStore,
        runner: Runner,
        rates: dict[str, float] | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        self.store = store
        self.runner = runner
        self.cancel = cancel or threading.Event()  # the runner watches it
        self.q: queue.Queue[str] = queue.Queue()
        self._thread: threading.Thread | None = None
        self.current: str | None = None
        # Wall-clock seconds per second of audio for each stage, learned from finished jobs.
        self.seconds_per_audio_s: dict[str, float] = {**DEFAULT_RATE, **(rates or {})}

    def start(self) -> None:
        # Jobs interrupted by a restart go back to the queue, oldest first.
        for job in reversed(self.store.list()):
            if job.status == "running" and job.attempts >= MAX_ATTEMPTS:
                # It took the process down every time (usually out of memory): stop the crash loop.
                job.status, job.stage, job.finished_at = "error", None, _now()
                job.set_error(
                    lambda: i18n.t(
                        "The analysis was interrupted several times, probably for lack of memory. "
                        "Try a shorter track or close other applications.",
                        "El análisis se interrumpió varias veces, probablemente por falta de memoria. "
                        "Prueba con un tema más corto o cierra otras aplicaciones.",
                    )
                )
                self.store.save(job)
            elif job.status in ("queued", "running"):
                job.status, job.stage, job.progress = "queued", None, 0.0
                self.store.save(job)
                self.q.put(job.id)
        self._thread = threading.Thread(target=self._loop, name="decomposer-worker", daemon=True)
        self._thread.start()

    def submit(self, job_id: str) -> None:
        self.q.put(job_id)

    def cancel_if_running(self, job_id: str) -> bool:
        """Stop the current analysis and delete its job."""
        if self.current != job_id:
            return False
        self.cancel.set()
        return True

    def pending(self) -> int:
        return self.q.qsize() + (1 if self.current else 0)

    def _loop(self) -> None:
        while True:
            job_id = self.q.get()
            try:
                self._run(job_id)
            except Exception:  # never let the worker die
                log.exception("worker crashed on %s", job_id)
            finally:
                self.current = None
                self.q.task_done()

    def _run(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None or job.status != "queued":
            return
        self.cancel.clear()
        self.current = job_id
        job.status, job.progress = "running", 0.0
        job.set_error(None)
        job.attempts += 1
        job.stage = "prepare"
        self.store.save(job)
        prog = _Progress(job, self.seconds_per_audio_s)
        stop = threading.Event()

        def on_progress(name: str, index: int, n: int) -> None:
            prog.stage(name, index, n)

        def ticker() -> None:  # smooth progress inside long stages (Demucs: no callback of its own)
            while not stop.wait(0.5):
                prog.tick()
                self.store.save(job)

        tick = threading.Thread(target=ticker, daemon=True)
        tick.start()
        t0 = time.monotonic()
        # Write next to the current results and swap at the end: a re-analysis that fails (or is cut by
        # a restart) must not destroy a good report.
        out, new = self.store.out_dir(job.id), self.store.dir(job.id) / "out.new"
        try:
            try:
                shutil.rmtree(new, ignore_errors=True)
                report = self.runner(job, self.store.input_path(job), new, on_progress)
            finally:
                stop.set()
                tick.join()  # it writes job.json too: let it finish before the final state
            old_report = read_report(out)
            shutil.rmtree(out, ignore_errors=True)
            os.replace(new, out)
            annotations.reconcile(self.store.dir(job.id), old_report, report)
        except Exception as e:
            failure = e
            if self.cancel.is_set():
                self.store.delete(job.id)
                return
            log.exception("job %s failed", job.id)
            shutil.rmtree(new, ignore_errors=True)
            job.stage = None
            if (out / "report.json").exists():
                job.status, job.progress = "done", 1.0
                job.set_error(
                    lambda: i18n.t(
                        "Could not re-analyse; the previous analysis is kept. {e}",
                        "No se pudo re-analizar; se conserva el análisis anterior. {e}",
                        e=friendly_error(failure),
                    )
                )
            else:
                job.status = "error"
                job.set_error(lambda: friendly_error(failure))
        else:
            prog.learn()
            job.status, job.stage, job.progress = "done", None, 1.0
            job.summary = summarize(report)
            job.duration_s = (report.get("source") or {}).get("duration_s")
            log.info("job %s done in %.1fs", job.id, time.monotonic() - t0)
        if self.cancel.is_set():  # asked to stop just as it ended
            self.store.delete(job.id)
            return
        job.finished_at = _now()
        job.attempts = 0  # it ended by itself, well or badly
        self.store.save(job)


def friendly_error(e: Exception) -> str:
    """What went wrong, for the user, in the current language."""
    from decomposer.audio import UnsupportedAudio

    if isinstance(e, UnsupportedAudio):
        return i18n.t(
            "{e}. Try WAV, AIFF, FLAC or MP3.", "{e}. Prueba con WAV, AIFF, FLAC o MP3.", e=e
        )
    from decomposer.api.runner import AnalysisFailed

    if isinstance(e, AnalysisFailed):
        return e.text()
    if isinstance(e, MemoryError):
        return i18n.t(
            "Not enough memory for this file. Try a shorter track.",
            "Sin memoria suficiente para este archivo. Prueba con un tema más corto.",
        )
    # The message may carry paths of this machine: it stays in the log.
    return i18n.t(
        "Unexpected error while analysing ({kind}). The details are in the terminal.",
        "Error inesperado al analizar ({kind}). El detalle está en la terminal.",
        kind=type(e).__name__,
    )
