# ADR-0004: Local app (API + UI) and Docker

- Status: accepted
- Date: 2026-12-16

## Context

The analysis already works from the CLI (Phase 1). To make it an everyday tool you need to be able to
drop a track in and listen to, see and download the result without a terminal. It has to be easy to install (Docker) and
run fast on the producer's Mac (Apple GPU). Later it will be a SaaS.

## Decision

- **One process**: FastAPI serves the API (`/api`, contract in `docs/api.md`) and the built UI (`web/dist`) from the
  same port. No Redis and no database: each analysis is a folder `DATA/jobs/<id>/` with `job.json`, the input
  audio and `out/`. The id is 12 hex characters of the file's sha256: uploading the same track twice does not re-analyse it.
- **One worker** (one thread). Demucs already uses every core or the GPU: two analyses at once only make both
  slower. On restart, interrupted jobs go back to the queue.
- **Progress** per graph stage (`Pipeline.run(on_progress=...)`), with cost-based weights and time interpolation
  within the long stages. The rates (seconds per second of audio) are learned from the jobs that
  finish on that machine.
- **UI**: React + Vite + TypeScript, with no component or charting libraries (custom SVG/canvas). Stems
  as MP3 (~190 kbps) and precomputed peaks (`peaks.json`) so no audio has to be decoded to draw.
- **Two ways to run it**:
  - **Native** (`make setup && make app`): uses the Mac GPU (MPS). A 6-min track takes ~1:40.
  - **Docker** (`docker compose up --build`): CPU PyTorch. Docker on macOS cannot see the Apple GPU, so
    Demucs takes ~4–6 min per track (measured: 5:42 for a 6-min track on an M1). It is the option for installing without touching Python or Node, and the basis of the SaaS
    worker.

## Consequences

- The SaaS swaps pieces behind interfaces that already exist: `JobStore` → database + object storage,
  `Worker` → queue + GPU workers (CUDA image), on-disk cache → shared cache. The analyzers do not change.
- No authentication: by default the app listens on `127.0.0.1`. `--host 0.0.0.0` (and Docker) open it to the local
  network; do not expose it to the internet as is.
- The user's data (audio, stems) stays on their disk (`./data` in Docker).
