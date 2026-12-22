# ADR-0001: Analyses are a graph of versioned analyzers with a content-addressed cache

- Status: accepted
- Date: 2026-12-16

## Context

The product will grow to dozens of analyses (groove, roles, arrangement, aesthetics) that depend on each other:
separation feeds the drums, the drums feed the grid, and the grid feeds the groove. Some steps are expensive
(separation costs minutes of GPU time) and others change very often during research.

## Decision

- Each analysis is a subclass of `Analyzer` with `name`, `version`, `requires`, `optional` and an immutable pydantic `Config`.
- `Pipeline` resolves the topological order from the requested targets and runs only what is needed.
- The cache key is `sha256(audio fingerprint, name, version, config, dependency keys)`.
  Bumping an analyzer's version invalidates only that analyzer and whatever depends on it.
- An analyzer that does not apply to the input raises `AnalyzerSkipped(reason)`. It is not an error: it propagates to its dependents and is recorded in the report.
- Intermediate results are domain objects (numpy arrays). Report results are pydantic models with `Measured[T]` (value + confidence + unit).

## Consequences

- Adding an analyzer does not touch the others. It is tested in isolation with synthetic inputs.
- The on-disk cache uses pickle. That is acceptable because it only reads files written by this same process, in its own directory.
  In the SaaS the cache moves to an object store and to a format without code execution (npz + JSON).
- The report always states which analyzer versions produced it, which makes results reproducible.
