"""HTTP API + static UI (docs/api.md). Run with `decomposer serve`, or
`uvicorn decomposer.api.app:create_app --factory`.

Configuration by environment (Docker sets them in docker-compose.yml):
- DECOMPOSER_DATA: where the library lives (default ~/.local/share/song-decomposer).
- DECOMPOSER_SEPARATOR: auto | demucs | hpss (default auto: Demucs if installed).
- DECOMPOSER_WEB: built UI folder (default: web/dist next to the source tree, if present).
- DECOMPOSER_MAX_UPLOAD_MB: upload limit (default 400).
- DECOMPOSER_CACHE: where the analysis cache lives (default ~/.cache/song-decomposer).
- DECOMPOSER_ACCESS_KEY: key the app asks for (default none; `serve` makes one when it opens to the network).
- DECOMPOSER_SANDBOX: 0 runs analyses without core/sandbox.py.
- DECOMPOSER_CACHE_GB: analysis cache size; least recently used entries go first (default 3).
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import tempfile
import threading
import time
import unicodedata
import zipfile
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from decomposer import __version__, i18n
from decomposer.api import annotations as qa
from decomposer.api.access import COOKIE, SESSION_S, Access, key_from_env
from decomposer.api.guard import Guard
from decomposer.api.jobs import Job, JobStore, Worker, read_report
from decomposer.api.lock import LibraryLock
from decomposer.core.cache import default_cache_dir
from decomposer.exporters.ableton import find_template, remember_template
from decomposer.i18n import t

log = logging.getLogger(__name__)

AUDIO_EXT = {".wav", ".wave", ".mp3", ".aif", ".aiff", ".flac", ".ogg", ".m4a", ".aac"}
CHUNK = 1 << 20
TMP_NAME = ".song-decomposer-tmp"
MAX_REFERENCES = 20
MAX_QUEUE = 100
MIN_FREE_BYTES = 1 << 30
MAX_MIDI_BYTES = 1 << 20  # ~300,000 events: more than any arrangement
MEDIA_TYPES = {
    ".mid": "audio/midi",
    ".mp3": "audio/mpeg",
    ".json": "application/json",
    ".md": "text/markdown; charset=utf-8",
    ".zip": "application/zip",
}


# Demucs htdemucs, seconds of work per second of audio (M1 GPU measured: 97 s total for 6 min).
SEPARATION_RATE = {"cuda": 0.05, "mps": 0.15, "cpu": 0.6}


class AccessKey(BaseModel):
    key: str = Field(max_length=200)


@dataclass
class Settings:
    data_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("DECOMPOSER_DATA", Path.home() / ".local" / "share" / "song-decomposer")
        )
    )
    # Not inside data_dir, which is shared with the Docker container: each has its own (ADR-0005).
    cache_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("DECOMPOSER_CACHE") or default_cache_dir())
    )
    separator: str = field(default_factory=lambda: os.environ.get("DECOMPOSER_SEPARATOR", "auto"))
    web_dir: Path | None = field(default_factory=lambda: _default_web_dir())
    max_upload_mb: int = field(
        default_factory=lambda: int(os.environ.get("DECOMPOSER_MAX_UPLOAD_MB", "400"))
    )
    access_key: str | None = field(default_factory=key_from_env, repr=False)


def _default_web_dir() -> Path | None:
    env = os.environ.get("DECOMPOSER_WEB")
    if env:
        return Path(env)
    repo = Path(__file__).resolve().parents[3] / "web" / "dist"
    return repo if repo.exists() else None


def run_analysis(settings: Settings, cancel: threading.Event):
    """The worker's runner: analyze one input file into out_dir and return the report as dict."""

    def runner(job: Job, src: Path, out: Path, on_progress) -> dict[str, Any]:
        from decomposer.api.runner import run_isolated

        return run_isolated(
            job, src, out, on_progress, settings.separator, settings.cache_dir, cancel
        )

    return runner


def device_info() -> tuple[str, str]:
    from decomposer.analyzers.separation import demucs_available

    if not demucs_available():
        return "hpss", "cpu"
    import torch

    if torch.cuda.is_available():
        return "demucs", "cuda"
    if torch.backends.mps.is_available():
        return "demucs", "mps"
    return "demucs", "cpu"


def private_folder(data_dir: Path) -> None:
    """The library is the user's unreleased music: nobody else on the machine reads it. Uploads and DAW
    packages use a temporary folder of ours in it (hundreds of MB; Docker's /tmp is memory).

    data_dir may be a folder the user already had: only what the app made is touched.
    """
    tmp = data_dir / TMP_NAME
    tmp.mkdir(parents=True, exist_ok=True)
    for (
        old
    ) in tmp.iterdir():  # left by a process that was killed; a day old, so not another instance's
        with suppress(OSError):
            if old.is_file() and time.time() - old.stat().st_mtime > 86_400:
                old.unlink()
    for d in (tmp, data_dir / "jobs"):
        with suppress(OSError):  # a mounted folder may belong to someone else
            d.chmod(0o700)
    os.environ["TMPDIR"] = tempfile.tempdir = str(tmp.resolve())


def safe_resolve(root: Path, path: str) -> Path | None:
    """A path inside root (already resolved), or None if it leaves it or cannot exist."""
    try:
        f = (root / path).resolve()
    except (ValueError, OSError):
        return None
    return f if f.is_relative_to(root) else None


def clean_name(name: str) -> str:
    """An uploaded file name, safe to show and to write into reports, XML, headers and zip entries."""
    name = unicodedata.normalize("NFC", name.replace("\\", "/").rsplit("/", 1)[-1])
    name = "".join(c for c in name if c.isprintable()).strip().lstrip(".")
    stem, dot, ext = name.rpartition(".")
    return f"{stem[:120]}{dot}{ext[:8]}" if stem else (name[:120] or "audio")


class Language:
    """?lang=es (or the X-Lang header) picks the language of every text in the answer; without either, the
    language the server runs in (English unless DECOMPOSER_LANG / `decomposer --lang` say otherwise).

    Pure ASGI, so the language is set in the context the whole request runs in: endpoints, the Guard's refusals,
    and sync endpoints, which Starlette runs in a worker thread with a copy of this context.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from urllib.parse import parse_qs

        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        headers = dict(scope.get("headers") or [])
        asked = (query.get("lang") or [None])[0] or headers.get(b"x-lang", b"").decode("latin-1")
        with i18n.use(asked or i18n.current()):
            await self.app(scope, receive, send)


def create_app(
    settings: Settings | None = None, start_worker: bool = True, lock: LibraryLock | None = None
) -> FastAPI:
    """lock: already acquired by the caller, who can then explain a refusal; otherwise taken at startup."""
    settings = settings or Settings()
    store = JobStore(settings.data_dir)
    sep, dev = device_info()
    cancel = threading.Event()
    worker = Worker(
        store,
        run_analysis(settings, cancel),
        cancel=cancel,
        rates={"separation": SEPARATION_RATE[dev]},
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        private_folder(settings.data_dir)
        remember_template(settings.data_dir)
        if not start_worker:
            yield
            return
        held = lock or LibraryLock(settings.data_dir)
        if lock is None:
            held.acquire()
        try:
            worker.start()
            yield
        finally:
            held.release()

    # No /docs: its page loads scripts from a CDN.
    app = FastAPI(
        title="Song Decomposer",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.store, app.state.worker, app.state.settings = store, worker, settings

    access = Access(settings.access_key) if settings.access_key else None
    app.add_middleware(Guard, max_body=(settings.max_upload_mb + 1) * CHUNK, access=access)

    app.add_middleware(
        Language
    )  # outside the Guard, so its refusals are worded in the language asked

    def job_or_404(job_id: str) -> Job:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, t("There is no such analysis", "No existe ese análisis"))
        return job

    @app.post("/api/access", status_code=204)
    def enter(body: AccessKey, request: Request) -> Response:
        if access is None:
            return Response(status_code=204)
        who = request.client.host if request.client else ""
        if wait := access.wait(who):
            raise HTTPException(
                429,
                t(
                    "Too many attempts: wait {s} s",
                    "Demasiados intentos: espera {s} s",
                    s=round(wait) + 1,
                ),
            )
        session = access.open(body.key, who)
        if session is None:
            raise HTTPException(
                401,
                t(
                    "That is not the key: it is in the terminal where you opened the app",
                    "Esa no es la clave: está en la terminal donde abriste la app",
                ),
            )
        response = Response(status_code=204)
        response.set_cookie(
            COOKIE,
            session,
            max_age=SESSION_S,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return response

    @app.get("/api/health")
    def health(request: Request) -> dict[str, Any]:
        cookie = request.cookies.get(COOKIE, "")
        if access is not None and not access.valid(cookie):
            return {"locked": True}
        sep, dev = device_info()
        if settings.separator == "hpss":
            sep = "hpss"
        return {"version": __version__, "separator": sep, "device": dev, "queue": worker.pending()}

    @app.get("/api/jobs")
    def list_jobs() -> list[dict[str, Any]]:
        return [store.complete_summary(j).public() for j in store.list()]

    @app.post("/api/jobs", status_code=201)
    def create_job(file: UploadFile = File(...)) -> Response:  # noqa: B008
        name = clean_name(file.filename or "audio")
        ext = Path(name).suffix.lower()
        if ext not in AUDIO_EXT:
            raise HTTPException(
                415,
                t(
                    "Unsupported format ({ext}).",
                    "Formato no soportado ({ext}).",
                    ext=ext or t("no extension", "sin extensión"),
                ),
            )
        if worker.pending() >= MAX_QUEUE:
            raise HTTPException(
                429,
                t(
                    "There are {n} tracks in the queue: wait for them to move on",
                    "Hay {n} temas en cola: espera a que avancen",
                    n=MAX_QUEUE,
                ),
            )
        if shutil.disk_usage(store.root).free < MIN_FREE_BYTES:
            raise HTTPException(
                507,
                t(
                    "Too little disk space left to analyse another track",
                    "Queda muy poco espacio en disco para analizar otro tema",
                ),
            )
        limit = settings.max_upload_mb * CHUNK
        h = hashlib.sha256()
        size = 0
        tmp = tempfile.NamedTemporaryFile(delete=False, dir=store.root, suffix=ext)
        try:
            with tmp:
                while chunk := file.file.read(CHUNK):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(
                            413,
                            t(
                                "File larger than {mb} MB.",
                                "Archivo de más de {mb} MB.",
                                mb=settings.max_upload_mb,
                            ),
                        )
                    h.update(chunk)
                    tmp.write(chunk)
            if size == 0:
                raise HTTPException(400, t("The file is empty.", "El archivo está vacío."))
            job_id = h.hexdigest()[:12]
            existing = store.get(job_id)
            if existing is not None and existing.status != "error":
                return JSONResponse(existing.public(), status_code=200)
            job = Job(id=job_id, filename=name, input_name=f"input{ext}")
            store.dir(job_id).mkdir(parents=True, exist_ok=True)
            os.replace(tmp.name, store.input_path(job))
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
        store.save(job)
        worker.submit(job.id)
        return JSONResponse(job.public(), status_code=201)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        return job_or_404(job_id).public()

    @app.get("/api/jobs/{job_id}/report")
    def get_report(job_id: str) -> FileResponse:
        job = job_or_404(job_id)
        f = store.out_dir(job_id) / i18n.report_name(i18n.current())
        if not f.exists():  # analysed before reports were bilingual
            f = store.out_dir(job_id) / "report.json"
        if job.status != "done" or not f.exists():
            raise HTTPException(
                404, t("The analysis is not finished yet", "El análisis todavía no termina")
            )
        return FileResponse(f, media_type="application/json")

    @app.get("/api/jobs/{job_id}/files/{path:path}")
    def get_file(job_id: str, path: str) -> FileResponse:
        job_or_404(job_id)
        out = store.out_dir(job_id).resolve()
        if path in (
            "report.json",
            "report.md",
        ):  # the report in the language asked, when there is one
            path = next(
                (
                    p
                    for p in (i18n.report_name(i18n.current(), path[7:]), path)
                    if (out / p).is_file()
                ),
                path,
            )
        f = safe_resolve(out, path)
        if f is None or not f.is_file():
            raise HTTPException(404, t("There is no such file", "No existe ese archivo"))
        download = f.suffix in (".mid", ".zip")
        return FileResponse(
            f,
            media_type=MEDIA_TYPES.get(f.suffix, "application/octet-stream"),
            filename=_download_name(job_or_404(job_id), f.name) if download else None,
        )

    @app.get("/api/jobs/{job_id}/bundle.zip")
    def bundle(job_id: str) -> FileResponse:
        from starlette.background import BackgroundTask

        from decomposer.api import bundle as daw

        job = job_or_404(job_id)
        if job.status != "done":
            raise HTTPException(
                404, t("The analysis is not finished yet", "El análisis todavía no termina")
            )
        title = Path(job.filename).stem
        zpath = daw.build(store.out_dir(job_id), title, find_template(settings.data_dir))
        return FileResponse(
            zpath,
            media_type="application/zip",
            headers={"Content-Disposition": _disposition(daw.package_name(title))},
            background=BackgroundTask(zpath.unlink, missing_ok=True),
        )

    @app.post("/api/jobs/{job_id}/groove-apply")
    def groove_apply(
        job_id: str,
        file: UploadFile = File(...),  # noqa: B008
        amount: float = Form(0.8),
    ) -> Response:
        from decomposer.exporters.midi import apply_groove
        from decomposer.pipeline import load_groove

        job_or_404(job_id)
        groove = store.out_dir(job_id) / "groove.json"
        if not groove.exists():
            raise HTTPException(
                404,
                t(
                    "This analysis has no groove template",
                    "Este análisis no tiene plantilla de groove",
                ),
            )
        if not 0.0 <= amount <= 1.0:
            raise HTTPException(
                422, t("amount must be between 0 and 1", "amount debe estar entre 0 y 1")
            )
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td) / "in.mid", Path(td) / "out.mid"
            data = file.file.read(MAX_MIDI_BYTES + 1)
            if len(data) > MAX_MIDI_BYTES:
                raise HTTPException(
                    413, t("The MIDI file is larger than 1 MB", "El MIDI pesa más de 1 MB")
                )
            src.write_bytes(data)
            try:
                n = apply_groove(src, load_groove(groove), dst, timing=amount)
            except (OSError, ArithmeticError, ValueError, EOFError, LookupError, TypeError) as e:
                raise HTTPException(
                    400, t("It is not a valid MIDI file", "No es un MIDI válido")
                ) from e
            data = dst.read_bytes()
        stem = Path(file.filename or t("pattern", "patron")).stem
        name = f"{stem} (groove {round(amount * 100)}%).mid"
        return Response(
            data,
            media_type="audio/midi",
            headers={"Content-Disposition": _disposition(name), "X-Notes-Moved": str(n)},
        )

    @app.post("/api/jobs/{job_id}/retry")
    def retry(job_id: str) -> dict[str, Any]:
        job = job_or_404(job_id)
        if job.status in ("queued", "running"):
            raise HTTPException(
                409, t("That analysis is already in the queue", "Ese análisis ya está en cola")
            )
        job.status, job.progress, job.stage, job.finished_at = "queued", 0.0, None, None
        job.set_error(None)
        store.save(job)
        worker.submit(job.id)
        return job.public()

    def report_or_404(job_id: str) -> dict[str, Any]:
        job = job_or_404(job_id)
        report = (
            read_report(store.out_dir(job_id), i18n.current()) if job.status == "done" else None
        )
        if report is None:
            raise HTTPException(
                404, t("The analysis is not finished yet", "El análisis todavía no termina")
            )
        return report

    @app.get("/api/compare")
    def compare_tracks(a: str, b: str) -> dict[str, Any]:
        """`a` against one reference, or the profile of several (`b` = comma-separated ids)."""
        from decomposer.insights.compare import closest, compare, compare_with_profile
        from decomposer.insights.text import dig

        ids = [x for x in b.split(",") if x]
        if not 1 <= len(ids) <= MAX_REFERENCES:
            raise HTTPException(
                422,
                t(
                    "Choose between 1 and {n} references",
                    "Elige entre 1 y {n} referencias",
                    n=MAX_REFERENCES,
                ),
            )
        if a in ids or len(set(ids)) != len(ids):
            raise HTTPException(422, t("Choose different tracks", "Elige temas distintos"))
        mine, refs = report_or_404(a), [report_or_404(x) for x in ids]

        def side(job_id: str, r: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": job_id,
                "filename": job_or_404(job_id).filename,
                "duration_s": dig(r, "source", "duration_s"),
                "bpm": dig(r, "tempo", "bpm", "value"),
                "total_bars": len(dig(r, "arrangement", "bars") or []),
                "sections": dig(r, "arrangement", "sections") or [],
                "energy_curve": dig(r, "arrangement", "energy_curve") or [],
            }

        near = closest(refs)
        result = compare(mine, refs[0]) if len(refs) == 1 else compare_with_profile(mine, refs)
        info = [side(x, r) for x, r in zip(ids, refs, strict=True)]
        return result | {
            "a": side(a, mine),
            "b": info[near],
            "profile": len(refs) > 1,
            "references": [{k: s[k] for k in ("id", "filename", "bpm")} for s in info],
        }

    @app.get("/api/jobs/{job_id}/notes")
    def job_notes(job_id: str) -> dict[str, Any]:
        from decomposer.insights.notes import notes

        return notes(store.out_dir(job_id), report_or_404(job_id))

    @app.get("/api/jobs/{job_id}/recipe")
    def job_recipe(job_id: str) -> dict[str, Any]:
        from decomposer.insights.recipe import recipe

        return recipe(report_or_404(job_id))

    # ------------------------------------------------------------ QA by ear (docs/api.md §3)

    @app.get("/api/jobs/{job_id}/annotations")
    def get_annotations(job_id: str) -> dict[str, Any]:
        job_or_404(job_id)
        ann = qa.load(store.dir(job_id))
        if not ann.analyzers:
            ann.analyzers = (qa.load_report(store.out_dir(job_id)) or {}).get("analyzers") or {}
        return ann.model_dump()

    @app.put("/api/jobs/{job_id}/annotations")
    def put_annotations(job_id: str, ann: qa.Annotations) -> dict[str, Any]:
        job_or_404(job_id)
        unknown = [k for k in ann.claims if qa.group_of(k) not in qa.CLAIM_LABELS]
        if unknown:
            raise HTTPException(
                422,
                t(
                    "Unknown claims: {x}",
                    "Afirmaciones desconocidas: {x}",
                    x=", ".join(unknown[:5]),
                ),
            )
        report = qa.load_report(store.out_dir(job_id))
        current = (report or {}).get("analyzers") or {}
        if ann.analyzers and ann.analyzers != current:
            # A tab left open since before a re-analysis: its verdicts judge the old report.
            raise HTTPException(
                409,
                t(
                    "The track was analysed again: reload before you go on reviewing",
                    "El tema se volvió a analizar: recarga antes de seguir revisando",
                ),
            )
        return qa.save(store.dir(job_id), ann, report).model_dump()

    @app.get("/api/jobs/{job_id}/golden.yaml")
    def golden_yaml(job_id: str) -> Response:
        job = job_or_404(job_id)
        text = qa.golden_yaml(job.filename, qa.load(store.dir(job_id)))
        return Response(
            text,
            media_type="application/yaml; charset=utf-8",
            headers={"Content-Disposition": _disposition(f"{Path(job.filename).stem}.yaml")},
        )

    @app.get("/api/reliability")
    def reliability() -> dict[str, Any]:
        """How often each kind of claim is right, and how that was found out."""
        from decomposer.insights.reliability import table

        return table()

    @app.get("/api/qa/summary")
    def qa_summary() -> dict[str, Any]:
        return qa.summary([qa.load(store.dir(j.id)) for j in store.list()])

    @app.get("/api/qa/golden.zip")
    def golden_zip() -> Response:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for j in store.list():
                ann = qa.load(store.dir(j.id))
                if ann.claims or ann.free_notes:
                    name = f"golden/annotations/{Path(j.filename).stem} [{j.id[:6]}].yaml"
                    z.writestr(name, qa.golden_yaml(j.filename, ann))
        return Response(
            buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": _disposition("golden set.zip")},
        )

    @app.delete("/api/jobs/{job_id}", status_code=204)
    def delete(job_id: str) -> Response:
        job_or_404(job_id)
        if worker.cancel_if_running(job_id):
            return Response(status_code=204)  # the worker deletes it once the analysis has stopped
        store.delete(job_id)
        return Response(status_code=204)

    if settings.web_dir is not None and (settings.web_dir / "index.html").exists():
        web = settings.web_dir.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def ui(path: str, request: Request) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            f = safe_resolve(web, path)
            if path and f is not None and f.is_file():
                return FileResponse(f)
            return FileResponse(web / "index.html")  # client-side routes

    return app


def _download_name(job: Job, name: str) -> str:
    return f"{Path(job.filename).stem} - {name}"


def _disposition(name: str) -> str:
    from urllib.parse import quote

    ascii_name = name.encode("ascii", "replace").decode().replace('"', "'")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
