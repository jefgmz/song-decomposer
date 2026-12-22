# Song Decomposer

[![CI](https://github.com/jefgmz/song-decomposer/actions/workflows/ci.yml/badge.svg)](https://github.com/jefgmz/song-decomposer/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

**English** · [Español](README.es.md)

Drop in a song and get back what a producer would want to know about it, and material to work with: the groove
and its microtiming, who plays what role in the mix, how the arrangement is built, what the sound is like, and the
drums and bass as MIDI, the stems, and a ready-made Ableton Live project.

Every figure says how likely it is to be right. Those probabilities are fitted and checked against public datasets,
and the app says plainly what has not been measured.

![Track page: arrangement, stems and groove](docs/img/track.png)

## What it does

- **Groove and microtiming:** BPM, swing, where each instrument sits against the kick, humanization, the pattern
  (four-on-the-floor, dembow, one drop, backbeat…), clap vs. percussion, bass/kick pocket.
- **Any rhythm:** 4/4 and 3/4, straight or triplet feel, with or without drums. If the pattern has a name it says
  so; if not, it describes what each piece plays.
- **Arrangement:** sections (intro, build, drop, breakdown, outro / verse, chorus…), what comes in and out, and
  transitions (kick out, risers, filters, fills).
- **Roles in the mix:** who leads each section and who owns the sub.
- **Sound:** spectral balance, stereo width, mono sub, sidechain (depth and release), punch.
- **For the DAW:** stems (Demucs), `drums.mid` and `bass.mid` with a tempo map, a groove template for Ableton's
  Groove Pool, "apply groove" for your own MIDI (works for FL Studio too), and an `.als` project with the stems,
  MIDI and a locator per section.
- **Compare with a reference:** loudness-matched A/B, jumping to the same drop in both tracks, and what to change
  first in yours.
- **Recipe:** the steps to rebuild the track in your DAW.
- **Review by ear:** mark each figure ✓ / ✗ / ?; your reviews become a golden set and the app tracks its accuracy
  "according to your ears". Guide: [docs/qa.md](docs/qa.md).
- **English or Spanish:** the UI, the reports and the CLI speak both.

## How accurate is it

Measured on material the models were not fitted on (`decomposer eval reliability`; details, and every attempt that
did not work, in [docs/eval-notes.md](docs/eval-notes.md)):

| Claim | Right | Measured on |
|---|---|---|
| Tempo | 81% exact, 93% counting double/half · electronic music 88% / 95% | 210 GTZAN clips (10 genres) · 189 Beatport tracks |
| Time signature (4/4, 3/4) | 93% | GTZAN |
| Key | 62% exact, 82% exact or a neighbouring key · electronic music 72% / 89% | 173 GTZAN clips · 220 Beatport tracks |
| Groove feel | 97% | 101 performances by real drummers (Groove MIDI Dataset) |
| Pattern name | 78% when it names one | real drummers |
| Drum hits (kick, snare, hats) | F1 0.83 | real drummers |
| Bass notes, through separation | F1 0.51 | songs rendered from MIDI (BabySlakh) |

Confidence is a calibrated probability: when the app says ≥ 90% for the tempo it is right 94% of the time; for the
downbeat 90%, for the key 90%.

![How reliable each claim is](docs/img/reliability.png)

## Run it

### Option A: Docker (easiest to install)

You need Docker Desktop or OrbStack and ~4 GB free for the image.

```bash
docker compose up --build
```

Open <http://localhost:8000> and drop a track. Your analyses stay in `./data` (the same library `make app` uses, so
you can switch between Docker and native).

On a Mac, Docker cannot use the Apple GPU: stem separation runs on the CPU (~4–6 min for a 6-minute track). For a
lighter image without Demucs (DSP separation, less accurate): `make docker-light`.

### Option B: native on a Mac (faster, uses the GPU)

You need [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
make setup   # Python + Demucs + builds the UI
make app     # opens http://localhost:8000
```

A 6-minute track takes about 1:40 on an M1.

![Library](docs/img/library.png)

## In the DAW

From each track's page, **Download for my DAW** gives you a .zip with the MIDI files, the stems as FLAC and a
README. **Everything starts at bar 1**: create a project at the track's BPM and drop MIDI and stems at bar 1; they
line up without moving anything.

- **Ableton Live, fastest:** open the package's `.als`: tempo, stems, MIDI and a locator per section are already
  there. It needs a constant tempo and Ableton installed on the Mac (`make app` copies its template to `./data`, and
  Docker uses it).
- **Ableton Live, by hand:** stems with Warp off (or Warp on with the project tempo equal to the track's). To steal
  the groove, drag `groove_template.mid` into a clip and use *right-click → Extract Groove(s)*.
- **FL Studio:** *File → Import → MIDI file*. To apply the groove to your own patterns use **Apply groove** in the
  app (or `decomposer groove-apply` in the terminal).

## Command line

```bash
uv run decomposer analyze ~/Music/track.wav          # → out/<name>/ (report, MIDI, groove)
uv run decomposer --lang es analyze track.wav        # the report in Spanish
uv run decomposer analyze drums.wav --separator passthrough   # the file is already a drum stem
uv run decomposer groove-apply my_pattern.mid out/track/groove.json --amount 0.8 -o my_pattern_groove.mid
uv run decomposer serve                              # the web app
uv run decomposer eval synthetic                     # evaluation against known ground truth
uv run decomposer data fetch-gmd && uv run decomposer eval gmd --limit 40
uv run decomposer data fetch giantsteps              # evaluation sets (0.9-1.5 GB each): gtzan, giantsteps, ballroom, babyslakh
uv run decomposer eval reliability --save            # how reliable each claim is, with everything downloaded
```

## How it is built

```mermaid
flowchart LR
  A[Audio file] --> S[Separation<br/>Demucs]
  A --> N[Neural beats<br/>Beat This!]
  S --> D[Drum onsets and voices]
  S --> B[Bass line]
  D --> G[Grid: tempo, metre, downbeat]
  N --> G
  G --> GR[Groove DNA]
  G --> P[Patterns]
  G --> AR[Arrangement]
  G --> R[Roles]
  G --> SO[Sound DNA]
  S --> K[Key]
  B --> K
  GR & P & AR & R & SO & K & B --> REP[Report EN/ES, MIDI, stems, .als]
```

- **An analyzer graph** (`src/decomposer/core/graph.py`): each analyzer declares what it needs and has a version and
  a config. Results are cached on disk by content hash, so changing one analyzer re-runs only it and what depends on
  it. Decisions are recorded as ADRs in [docs/adr/](docs/adr/).
- **Every value is a `Measured[T]`:** the value plus the probability that it is right, fitted against data.
- **Measured, not guessed:** synthetic scenarios with exact ground truth, real drummers (GMD), and four more public
  music datasets, each split into a `dev` half for design and a `test` half used only for reporting.
- **Secure by default** ([ADR-0005](docs/adr/0005-security.md)): your music never leaves your computer. Each analysis
  runs in its own sandboxed process (Seatbelt on macOS, Landlock + seccomp on Linux) with no network and no access to
  the rest of the disk; models load only with a pinned hash; the cache refuses to unpickle code; the audio decoders
  are fuzzed. On a home network the app asks for an access key.
- **App:** FastAPI backend with an on-disk job queue and a React + Vite + TypeScript UI with no UI libraries
  ([docs/design.md](docs/design.md)). The backend ↔ UI contract is [docs/api.md](docs/api.md).

To open it from a phone or tablet on your home network:

```bash
uv run decomposer serve --data ./data --host 0.0.0.0
```

The terminal shows the address and an **access key**, asked once per device. Only on a trusted network, never open to
the internet.

## Development

```bash
uv sync --extra app --extra separation
uv run pytest -q             # fast tests
uv run ruff check src tests
cd web && npm run dev        # UI with live reload (proxies /api → localhost:8000)
cd web && npm run dev:mock   # UI with sample data, no backend
```

The analysis cache (separated stems, ~500 MB per track) is capped with `DECOMPOSER_CACHE_GB` (3 GB by default); the
least used is deleted first.

Plan: [docs/PLAN.md](docs/PLAN.md) · Decisions: [docs/adr/](docs/adr/) · Measured accuracy:
[docs/eval-notes.md](docs/eval-notes.md)

## Status and next steps

A personal tool first, built to become a product. Next: the author's listening QA and golden set; better bass
transcription through separation (separation costs ~16 points of note F1); a set of real recorded reggaetón tracks
to tune the dembow threshold; cloud deployment.

## Built with

Designed and built by Jeferson Gómez (developer and music producer) with [Claude Code](https://claude.com/claude-code)
as a pair programmer; [CLAUDE.md](CLAUDE.md) holds the rules it works under. Models, libraries and datasets are
credited in [THIRD_PARTY.md](THIRD_PARTY.md).

## License

[MIT](LICENSE)
