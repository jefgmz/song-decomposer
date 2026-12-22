"""QA by ear: the producer's reviews of each claim, exported as golden-set annotations (docs/api.md §3).

Reviews live next to the job (annotations.json). A review that confirms a claim, or corrects it, is ground
truth in the format of docs/golden-set.md; the aggregate is accuracy "by your ears" per kind of claim.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from decomposer.i18n import pick

Verdict = Literal["ok", "wrong", "unsure"]

# The kinds of claim a review can judge, and their label (English, Spanish).
CLAIM_LABELS: dict[str, tuple[str, str]] = {
    "tempo.bpm": ("BPM", "BPM"),
    "key": ("Key", "Tonalidad"),
    "groove.feel": ("Feel (straight / ternary)", "Feel (binario / ternario)"),
    "groove.swing_16": ("16th swing", "Swing de semicorcheas"),
    "patterns.best": ("Drum pattern", "Patrón de batería"),
    "voices.snare": ("Snare / clap vs percussion", "Snare / clap vs percusión"),
    "pocket.role": ("Bass role vs kick", "Rol del bajo vs kick"),
    "arrangement.section": ("Arrangement sections", "Secciones del arreglo"),
    "arrangement.transition": ("Transitions", "Transiciones"),
    "roles.protagonist": ("Lead element of the mix", "Protagonista de la mezcla"),
    "roles.sub_owner": ("Who owns the sub", "Quién ocupa el sub"),
    "sound.sidechain": ("Sidechain", "Sidechain"),
    "sound.sub_mono": ("Mono sub", "Sub en mono"),
    "sound.brightness": ("Brightness / balance", "Brillo / balance"),
    "bassline.movement": ("Bass movement", "Movimiento del bajo"),
    "bassline.notes": ("Notes in bass.mid", "Notas de bass.mid"),
    "drums.kick": ("Kicks in drums.mid", "Kicks de drums.mid"),
}


def claim_label(claim: str) -> str:
    """The label of a kind of claim in the current language; unknown ones as they are."""
    return pick(*CLAIM_LABELS[claim]) if claim in CLAIM_LABELS else claim


class ClaimReview(BaseModel):
    verdict: Verdict
    correction: str | None = None
    note: str | None = None
    claimed: str | None = None  # as the UI showed it ("G♯ minor", "G♯ menor")
    value: Any = None  # the reviewed value itself ("G# minor"), set by the backend


class Annotations(BaseModel):
    claims: dict[str, ClaimReview] = Field(default_factory=dict)
    genre: str | None = None
    free_notes: str | None = None
    # Reviews of values a later analysis no longer reports. Still ground truth about the song.
    archived: list[dict[str, Any]] = Field(default_factory=list)
    analyzers: dict[str, str] = Field(default_factory=dict)
    updated_at: str | None = None


def path(job_dir: Path) -> Path:
    return job_dir / "annotations.json"


def load(job_dir: Path) -> Annotations:
    f = path(job_dir)
    if not f.exists():
        return Annotations()
    try:
        return Annotations.model_validate_json(f.read_text())
    except ValueError:
        return Annotations()


# Where each claim lives in the report.
_PATHS: dict[str, tuple[str, ...]] = {
    "tempo.bpm": ("tempo", "bpm", "value"),
    "key": ("key", "key", "value"),
    "groove.feel": ("groove", "feel", "value"),
    "groove.swing_16": ("groove", "swing_16", "value"),
    "patterns.best": ("patterns", "best", "value"),
    "pocket.role": ("pocket", "role", "value"),
    "roles.protagonist": ("roles", "protagonist", "value"),
    "roles.sub_owner": ("roles", "low_end", "sub_owner", "value"),
    "sound.sidechain": ("sound", "sidechain", "detected", "value"),
    "sound.sub_mono": ("sound", "stereo", "sub_mono", "value"),
    "sound.brightness": ("sound", "spectral_balance", "tilt_db_per_oct"),
    "bassline.movement": ("bassline", "movement", "value"),
    "bassline.notes": ("bassline", "notes"),
}
_LISTS = {
    "arrangement.section": ("sections", ("label", "start_bar")),
    "arrangement.transition": ("transitions", ("kind", "bar")),
}


def claim_value(report: dict[str, Any], claim: str) -> Any:
    """What the report says for a claim, in canonical form (None if it no longer says anything)."""
    group, _, index = claim.partition(":")
    if group in _LISTS:
        name, fields = _LISTS[group]
        items = (report.get("arrangement") or {}).get(name) or []
        if not index.isdecimal() or int(index) >= len(items):
            return None
        return {k: items[int(index)].get(k) for k in fields}
    if group in ("voices.snare", "drums.kick"):  # judged as a whole: tied to the analyzer version
        return (report.get("analyzers") or {}).get("voices" if group == "voices.snare" else "drums")
    cur: Any = report
    for k in _PATHS.get(group, ()):
        cur = cur.get(k) if isinstance(cur, dict) else None
    return None if cur is report else cur


def reconcile(job_dir: Path, old: dict[str, Any] | None, new: dict[str, Any]) -> None:
    """After a re-analysis: keep each review attached to the value it judged.

    A section that moved from index 3 to 2 takes its review along. A review of something the new
    report no longer says is archived: a "correct" for the old key must not vouch for the new one.
    """
    if not path(job_dir).exists():
        return
    ann = load(job_dir)
    kept: dict[str, ClaimReview] = {}
    archived = list(ann.archived)
    for claim, review in ann.claims.items():
        value = review.value if review.value is not None else claim_value(old or {}, claim)
        target = claim if claim_value(new, claim) == value else None
        group = group_of(claim)
        if target is None and group in _LISTS:
            items = (new.get("arrangement") or {}).get(_LISTS[group][0]) or []
            same = [i for i in range(len(items)) if claim_value(new, f"{group}:{i}") == value]
            target = f"{group}:{same[0]}" if same else None
        if target is not None and target not in kept:
            kept[target] = review
        else:
            entry = review.model_dump(exclude_none=True) | {"claim": claim, "value": value}
            archived.append(entry | {"analyzers": ann.analyzers})
    ann.claims = kept
    save(job_dir, ann, new, archived)


def save(
    job_dir: Path,
    ann: Annotations,
    report: dict[str, Any] | None,
    archived: list[dict[str, Any]] | None = None,
) -> Annotations:
    """archived=None keeps the stored archive: the UI does not know about it."""
    ann.updated_at = datetime.now(UTC).isoformat(timespec="seconds")
    if report is not None:
        ann.analyzers = dict(report.get("analyzers") or {})
        for claim, review in ann.claims.items():
            review.value = claim_value(report, claim)
    ann.archived = load(job_dir).archived if archived is None else archived
    tmp = path(job_dir).with_suffix(f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(ann.model_dump_json(indent=1))
    os.replace(tmp, path(job_dir))
    return ann


def group_of(claim: str) -> str:
    return claim.split(":", 1)[0]


# ---------------------------------------------------------------- golden set export


def _truth(review: ClaimReview | None) -> Any:
    """What the producer says is true: the claim if confirmed, the correction if corrected."""
    if review is None:
        return None
    if review.verdict == "ok":
        return review.value if review.value is not None else review.claimed
    if review.verdict == "wrong" and review.correction:
        return review.correction.strip()
    return None


def _number(s: Any) -> float | None:
    if s is None:
        return None
    try:
        return float(str(s).replace(",", ".").replace("%", "").replace("BPM", "").strip())
    except ValueError:
        return None


def golden(filename: str, ann: Annotations) -> dict[str, Any]:
    """The annotation as docs/golden-set.md describes it, keeping only what the producer confirmed."""
    c = _with_archived_truth(ann)
    out: dict[str, Any] = {"file": filename}
    if ann.genre:
        out["genre"] = ann.genre
    bpm = _number(_truth(c.get("tempo.bpm")))
    if bpm is not None:
        out["bpm"] = round(bpm, 2)
    if key := _truth(c.get("key")):
        out["key"] = key
    groove: dict[str, Any] = {}
    if feel := _truth(c.get("groove.feel")):
        groove["feel"] = feel
    swing = _number(_truth(c.get("groove.swing_16")))
    if swing is not None:
        groove["swing_16"] = round(swing, 1)
    if groove:
        out["groove"] = groove
    if pattern := _truth(c.get("patterns.best")):
        out["patterns"] = [pattern]
    bass: dict[str, Any] = {}
    if role := _truth(c.get("pocket.role")):
        bass["role"] = role
    if prot := _truth(c.get("roles.protagonist")):
        bass["protagonist"] = prot == "bass"
    if bass:
        out["bass"] = bass
    sections = _sections(c)
    if sections:
        out["sections"] = sections
    notes = [ann.free_notes] if ann.free_notes else []
    notes += [f"{k}: {r.note}" for k, r in sorted(c.items()) if r.note]
    if notes:
        out["free_notes"] = " | ".join(notes)
    # The raw reviews, for the eval harness (every verdict, also ✗ without a correction and ?).
    out["reviews"] = {k: r.model_dump(exclude_none=True) for k, r in sorted(ann.claims.items())}
    if ann.archived:
        out["archived_reviews"] = ann.archived
    if ann.analyzers:
        out["analyzers"] = ann.analyzers
    return out


def _with_archived_truth(ann: Annotations) -> dict[str, ClaimReview]:
    """Current reviews, plus archived ones for claims with no current verdict that settles them."""
    out = dict(ann.claims)
    for n, entry in enumerate(reversed(ann.archived)):  # newest first
        claim = entry.get("claim", "")
        review = ClaimReview.model_validate(
            {k: v for k, v in entry.items() if k in ClaimReview.model_fields}
        )
        if group_of(claim) in _LISTS:
            out[f"{claim}:archived{n}"] = review
        elif _truth(out.get(claim)) is None and _truth(review) is not None:
            out[claim] = review
    return out


def _sections(claims: dict[str, ClaimReview]) -> list[dict[str, Any]]:
    """Section starts the producer confirmed or corrected (bars from 1), from the reviewed values."""
    found: dict[int, str] = {}
    for claim, r in claims.items():
        if group_of(claim) != "arrangement.section" or r.verdict == "unsure":
            continue
        if not isinstance(r.value, dict):
            continue
        bar, label = int(r.value["start_bar"]) + 1, str(r.value["label"])
        if r.verdict == "wrong":
            if not r.correction:
                continue
            # "breakdown", "bar 33" / "compás 33" or "breakdown, bar 33"
            words = r.correction.strip().lower().replace(",", " ").split()
            nums = [int(w) for w in words if w.isdecimal()]
            labels = [w for w in words if w.isalpha() and w not in ("compás", "compas", "bar")]
            bar = nums[0] if nums else bar
            label = labels[0] if labels else label
        found.setdefault(bar, label)
    return [{"bar": b, "label": found[b]} for b in sorted(found)]


def golden_yaml(filename: str, ann: Annotations) -> str:
    return yaml.safe_dump(golden(filename, ann), allow_unicode=True, sort_keys=False, width=100)


# ---------------------------------------------------------------- accuracy by ear


def summary(items: list[Annotations]) -> dict[str, Any]:
    counts: dict[str, dict[str, int]] = {}
    songs = reviewed = 0
    for ann in items:
        if not ann.claims:
            continue
        songs += 1
        for claim, r in ann.claims.items():
            g = counts.setdefault(group_of(claim), {"ok": 0, "wrong": 0, "unsure": 0})
            g[r.verdict] += 1
            reviewed += 1
    order = list(CLAIM_LABELS)
    rows = []
    for claim in sorted(counts, key=lambda k: order.index(k) if k in order else len(order)):
        g = counts[claim]
        decided = g["ok"] + g["wrong"]
        rows.append(
            {
                "claim": claim,
                "label": claim_label(claim),
                **g,
                "accuracy": round(g["ok"] / decided, 3) if decided else None,
            }
        )
    return {"songs": songs, "reviewed": reviewed, "by_claim": rows}


def load_report(out_dir: Path) -> dict[str, Any] | None:
    f = out_dir / "report.json"
    try:
        return json.loads(f.read_text()) if f.exists() else None
    except ValueError:
        return None
