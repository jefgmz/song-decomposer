# ADR-0002: Local-first core, the same code on the Mac and in the cloud

- Status: accepted
- Date: 2026-12-16

## Context

The first user is a producer with a 16 GB M1 MacBook. The end goal is a SaaS.

## Decision

- `decomposer` is a Python package with no UI and no networking. The CLI, the future local UI and the SaaS workers are thin wrappers.
- Heavy models (PyTorch, Demucs) are **optional extras** (`pip install song-decomposer[separation]`).
  Without them the pipeline falls back to DSP backends (HPSS) and lowers the confidence.
- The device is resolved at runtime: `cuda` → `mps` → `cpu`, falling back to CPU if an operation is not supported on MPS.
- No dataset or audio is stored in the repo. Datasets are downloaded to `~/.cache/song-decomposer/datasets`.

## Consequences

- You can iterate without a GPU or large downloads. The groove part works with pure DSP.
- In the SaaS the storage (S3/R2), the cache (object store) and the device (CUDA) change, not the analyzers.
