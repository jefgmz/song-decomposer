# Song Decomposer: working in this repo

Instructions for AI coding agents (and a quick orientation for people). The project was built with Claude Code;
these are the rules it works under.

- Plan and vision: `docs/PLAN.md`. Decisions: `docs/adr/`. Why every threshold has the value it has: `docs/eval-notes.md`.
- Code, comments and docs in English. Product text (report, UI, API messages, CLI) exists in English and Spanish:
  write each sentence once in both with `decomposer.i18n.t("English", "Español")` (UI: `web/src/i18n/`).
- Python ≥ 3.11 with `uv`. `uv run pytest` (fast), `uv run pytest -m slow` (end-to-end), `uv run ruff check src tests`.

## Rules

- **Every change to an analyzer is measured.** Run `uv run decomposer eval synthetic` (all scenarios must pass) and,
  if it touches drums or the grid, `uv run decomposer eval gmd --limit 40` (must not get worse than the baseline).
  Write the measurement down in `docs/eval-notes.md`.
- **The tool is for any rhythm.** A change to tempo, metre, key or patterns is also measured with `eval reliability`
  (GTZAN, GiantSteps, Ballroom, GMD, BabySlakh). Design on the `dev` half; the `test` half is only for reporting.
- **Confidence is a probability of being right.** Don't invent it: fit it against data. What nobody measured is
  declared in `insights/reliability.py`.
- When you change an analyzer's logic, bump its `version`: that invalidates its cache and its dependents'.
- A new analyzer = an `Analyzer` subclass with `@register`, a pydantic `Config` and a result with `Measured[T]`
  (value + confidence). It is added in `pipeline.build_pipeline` and in `exporters/report.py`. If it writes text
  for people, set `localized = True` (its cache depends on the language).
- Timing is measured on the original signal, never on STFT-masked signals (pre-echo).
- The pattern templates (`rhythm.TEMPLATES`) are the single source of truth for the matcher, the downbeat and the
  synthetic generator.
- No audio and no datasets in git. Datasets live in `~/.cache/song-decomposer/datasets`
  (`decomposer data fetch <name>`, size and hash pinned). They are large (1-2 GB each): ask before downloading.
- Never commit names of commercial tracks used for testing; refer to them by pseudonym.

## App (API + UI + Docker)

- Backend ↔ UI contract: `docs/api.md`. If you change a report field or an endpoint, change both sides.
- Backend: `src/decomposer/api/` (FastAPI, jobs on disk, one worker). UI: `web/` (React + Vite + TS, no UI
  libraries). `cd web && npm run dev:mock` works on the UI without a backend; `npm run build` produces `web/dist`,
  which the backend serves.
- `uv run decomposer serve` (native, Mac GPU) or `docker compose up --build` (CPU). See ADR-0004.
- Security: `docs/adr/0005-security.md`. Nothing that comes from an uploaded file is handed to a program that guesses
  the format; models load only by hash (`core/weights.py`). `make audit` checks dependencies.
- The analysis runs confined (`core/sandbox.py`): no network and no reads outside its track. If an analyzer needs a
  new file or model, it is downloaded beforehand (`core/weights.fetch`) and added to what is allowed; the
  confinement is never opened.
- Interface: `docs/design.md`. Vivid colours belong only to the stems.
- `uv run decomposer eval golden` compares reports with what the producer marked by ear.
