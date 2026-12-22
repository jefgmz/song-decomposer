"""The current reports against the producer's ears: what the QA stage confirmed or corrected.

Truth comes from the reviews (api/annotations.py), including those of values an older analysis reported, so
a review keeps judging every later version. Unlike the accuracy page of the app, which counts verdicts,
this re-checks each truth against what the report says now.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from decomposer.analyzers.tonal import PITCHES
from decomposer.api import annotations as qa
from decomposer.api.jobs import JobStore, read_report
from decomposer.i18n import t
from decomposer.insights.text import dig

BPM_TOLERANCE = 0.5
SWING_TOLERANCE = 2.0
SECTION_TOLERANCE_BARS = 1

Check = tuple[str, str, Any, Any, bool]  # song, claim, truth, reported, ok


def parse_key(key: Any) -> tuple[int, str] | None:
    """(pitch class, mode) of "G# minor" / "Ab min" / "sol"-free variants, or None."""
    parts = str(key).replace("♯", "#").replace("♭", "b").split()
    if not parts:
        return None
    note, mode = (
        parts[0][:1].upper() + parts[0][1:],
        (parts[1] if len(parts) > 1 else "major").lower(),
    )
    flat = note.endswith("b") and len(note) > 1
    name = note[:-1] if flat else note
    if name not in PITCHES:
        return None
    minor = mode.startswith(("min", "men")) or mode == "m"
    return (PITCHES.index(name) - flat) % 12, "minor" if minor else "major"


def _close(truth: Any, got: Any, tolerance: float) -> bool:
    return got is not None and abs(float(truth) - float(got)) <= tolerance


def check(song: str, truth: dict[str, Any], report: dict[str, Any]) -> list[Check]:
    out: list[Check] = []

    def add(claim: str, want: Any, got: Any, ok: bool) -> None:
        out.append((song, claim, want, got, ok))

    if "bpm" in truth:
        got = dig(report, "tempo", "bpm", "value")
        add("tempo.bpm", truth["bpm"], got, _close(truth["bpm"], got, BPM_TOLERANCE))
    if "key" in truth and (want := parse_key(truth["key"])):
        got = dig(report, "key", "key", "value")
        add("key", truth["key"], got, got is not None and parse_key(got) == want)
    groove = truth.get("groove") or {}
    if "feel" in groove:
        got = dig(report, "groove", "feel", "value")
        add("groove.feel", groove["feel"], got, got == groove["feel"])
    if "swing_16" in groove:
        got = dig(report, "groove", "swing_16", "value")
        add(
            "groove.swing_16",
            groove["swing_16"],
            got,
            _close(groove["swing_16"], got, SWING_TOLERANCE),
        )
    for want_pattern in truth.get("patterns") or []:
        got = dig(report, "patterns", "best", "value")
        add("patterns.best", want_pattern, got, got == want_pattern)
    bass = truth.get("bass") or {}
    if "role" in bass:
        got = dig(report, "pocket", "role", "value")
        add("pocket.role", bass["role"], got, got == bass["role"])
    if "protagonist" in bass:
        got = dig(report, "roles", "protagonist", "value")
        add("roles.protagonist", bass["protagonist"], got, (got == "bass") == bass["protagonist"])
    sections = dig(report, "arrangement", "sections") or []
    for want_section in truth.get("sections") or []:
        hit = min(
            sections, key=lambda s: abs(s["start_bar"] + 1 - want_section["bar"]), default=None
        )
        got = (
            None
            if hit is None
            else t(
                "{label}, bar {n}",
                "{label}, compás {n}",
                label=hit["label"],
                n=hit["start_bar"] + 1,
            )
        )
        ok = (
            hit is not None
            and hit["label"] == want_section["label"]
            and abs(hit["start_bar"] + 1 - want_section["bar"]) <= SECTION_TOLERANCE_BARS
        )
        add(
            "arrangement.section",
            t(
                "{label}, bar {n}",
                "{label}, compás {n}",
                label=want_section["label"],
                n=want_section["bar"],
            ),
            got,
            ok,
        )
    return out


def evaluate(data_dir: Path) -> list[Check]:
    store = JobStore(data_dir)
    out: list[Check] = []
    for job in store.list():
        ann = qa.load(store.dir(job.id))
        report = read_report(store.out_dir(job.id))
        if report is not None and (ann.claims or ann.archived):
            out += check(job.filename, qa.golden(job.filename, ann), report)
    return out


def by_claim(checks: list[Check]) -> dict[str, tuple[int, int]]:
    """claim → (right, total)."""
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for _, claim, _, _, ok in checks:
        out[claim][0] += ok
        out[claim][1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}
