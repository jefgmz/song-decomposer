"""What each figure of the report is worth: `decomposer eval reliability`.

Runs the analysis over music and drummers it was not designed on, and writes insights/reliability.json, which
the app shows next to the results. A claim nobody has checked says so.
"""

from __future__ import annotations

import json
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np

from decomposer.eval.gtzan import reliability, tempo_level

SWING_TOLERANCE = 2.0


def _drummer(row: dict) -> dict | None:
    """The claims about drums, against what the drummer really played (GMD)."""
    from decomposer.analyzers.beats import track
    from decomposer.analyzers.drums import INSTRUMENTS, detect_drums
    from decomposer.analyzers.grid import fit_grid
    from decomposer.analyzers.groove import analyze_groove
    from decomposer.analyzers.patterns import match_patterns
    from decomposer.core.graph import AnalyzerSkipped
    from decomposer.eval.gmd import fetch_gmd, load_performance
    from decomposer.eval.metrics import onset_score
    from decomposer.eval.oracle import oracle_grid, oracle_hits
    from decomposer.eval.synth import render_events

    perf = load_performance(fetch_gmd(), row)
    if perf.duration < 15 or len(perf.times("kick")) < 8:
        return None
    drums, _ = render_events(perf.events, perf.duration, seed=zlib.crc32(perf.id.encode()))
    x = (drums / (max(np.abs(drums).max(), 1e-9) / 0.89)).astype(np.float32)
    hits = detect_drums(x, 44100)
    try:
        grid = fit_grid(hits, perf.duration, mix=x, sr=44100, neural=track(x, 44100))
    except AnalyzerSkipped:
        return None
    if tempo_level(grid.bpm, perf.bpm) != "exact":
        return None  # the tempo has its own row; these ask what is true once the beat is right
    truth = oracle_hits(
        {i: perf.times(i) for i in INSTRUMENTS}, {i: perf.velocities(i) for i in INSTRUMENTS}
    )
    real = oracle_grid(perf.beats, perf.duration, perf.times("kick"))
    got, want = analyze_groove(hits, grid), analyze_groove(truth, real)
    named, really = match_patterns(hits, grid).best, match_patterns(truth, real).best
    f1 = [
        onset_score(hits.get(i).times, perf.times(i), ignore=perf.ignored()).f1
        for i in INSTRUMENTS
        if len(perf.times(i))
    ]
    out: dict = {"hits_f1": float(np.mean(f1))}
    out |= {"groove.feel": (got.feel.value == want.feel.value, got.feel.confidence)}
    if got.swing_16 and want.swing_16:
        off = abs(got.swing_16.value - want.swing_16.value)
        out["groove.swing_16"] = (off <= SWING_TOLERANCE, got.swing_16.confidence)
    if named is not None:
        out["patterns.best"] = (
            really is not None and named.value == really.value,
            named.confidence,
        )
    return out


def drummers(limit: int, jobs: int = 4) -> tuple[dict[str, list[tuple[bool, float]]], list[float]]:
    """(claims right and their confidence, F1 of the hits of each performance)."""
    from concurrent.futures import ProcessPoolExecutor

    from decomposer.eval.gmd import fetch_gmd, load_index, select

    rows = select(load_index(fetch_gmd()), limit)
    with ProcessPoolExecutor(jobs) as pool:
        found = [r for r in pool.map(_drummer, rows) if r]
    pairs: dict[str, list[tuple[bool, float]]] = defaultdict(list)
    f1 = [r.pop("hits_f1") for r in found]
    for r in found:
        for claim, pair in r.items():
            pairs[claim].append(pair)
    return pairs, f1


def _pool(rows: list[dict], basis: str) -> dict:
    """Per claim: how often right, by level of confidence and by genre."""
    pairs: dict[str, list[tuple[bool, float]]] = defaultdict(list)
    genres: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for claim, (ok, said) in r["claims"].items():
            pairs[claim].append((ok, said))
            genres[claim][r["genre"]].append(ok)
    out = {}
    for claim, p in pairs.items():
        by = {g: round(float(np.mean(v)), 2) for g, v in genres[claim].items() if len(v) >= 8}
        out[claim] = {"basis": basis, **reliability(p), "genres": by}
    levels = [r["tempo_level"] for r in rows if "tempo_level" in r]
    if levels:
        out["tempo.bpm"]["near"] = round(float(np.mean([v != "wrong" for v in levels])), 3)
    keys = [r["key_relation"] for r in rows if "key_relation" in r]
    if keys:
        out["key"]["near"] = round(float(np.mean([v != "other" for v in keys])), 3)
    return out


def bass_notes() -> dict | None:
    """Notes of the bass against the MIDI the songs were rendered from (BabySlakh), through our separation."""
    from decomposer.analyzers.bassline import transcribe
    from decomposer.eval.datasets import babyslakh
    from decomposer.eval.gtzan import stems_of

    songs = [s for s in babyslakh() if s.split == "test"] if _has("babyslakh") else []
    if not songs:
        return None
    scores = []
    for song in songs:
        bass = stems_of(song).stems["bass"]
        notes, _ = transcribe(bass.mono(), bass.sr)
        # Slakh basses sound an octave under the MIDI they were rendered from.
        found = [(n.start_s, n.pitch + 12) for n in notes]
        truth = [(s, p) for s, _, p in song.bass_notes()]
        scores.append(note_f1(found, truth, lag=render_lag(found, truth)))
    return {"basis": "rendered", "n": len(songs), "right": round(float(np.mean(scores)), 3)}


def render_lag(found: list[tuple[float, int]], truth: list[tuple[float, int]]) -> float:
    """How late the rendered audio sounds after its MIDI, in seconds: the most common offset of same-pitch notes.

    Slakh's sampled basses start 5-45 ms after their note-on, one constant per instrument patch (finding 36). It is
    the render, not the transcription: judging starts at ±50 ms without it fails a song for its patch."""
    t_true = np.array([t for t, _ in truth])
    p_true = np.array([p for _, p in truth])
    offsets = []
    for t, p in found:
        same = t_true[p_true == p]
        if len(same):
            d = t - same[np.argmin(np.abs(t - same))]
            if abs(d) < 0.1:
                offsets.append(d)
    if len(offsets) < 20:
        return 0.0
    counts, edges = np.histogram(offsets, bins=np.arange(-0.1, 0.1001, 0.005))
    return float(edges[np.argmax(counts)] + 0.0025)


def note_f1(
    found: list[tuple[float, int]],
    truth: list[tuple[float, int]],
    window: float = 0.05,
    lag: float = 0.0,
) -> float:
    """Notes right in start (±50 ms) and pitch, matched one to one. lag: how late the audio is (render_lag)."""
    used: set[int] = set()
    hit = 0
    truth = [(t + lag, p) for t, p in truth]
    for t, p in found:
        for j, (rt, rp) in enumerate(truth):
            if j not in used and rp == p and abs(t - rt) <= window:
                used.add(j)
                hit += 1
                break
    return 2 * hit / (len(found) + len(truth)) if found or truth else 1.0


def _has(name: str) -> bool:
    from decomposer.eval.datasets import root

    return root(name).exists()


def measure(per_genre: int | None = None, drummer_limit: int = 150) -> dict:
    """Every suite whose data is on this computer (docs/eval-notes.md, findings 31-35)."""
    from decomposer.eval.gtzan import evaluate_gtzan

    out = _pool(evaluate_gtzan(per_genre), "songs")
    if _has("giantsteps"):
        from decomposer.eval.datasets import giantsteps

        edm = [
            c for c in giantsteps() if c.split == "test" and (c.stems_dir / "vocals.flac").exists()
        ]
        for claim, m in _pool(evaluate_gtzan(which=edm), "songs").items():
            out.setdefault(claim, m)["electronic"] = {k: m[k] for k in ("n", "right", "said")} | (
                {"near": m["near"]} if "near" in m else {}
            )
    claims, hits_f1 = drummers(drummer_limit)
    for claim, p in claims.items():
        out[claim] = {"basis": "drummers", **reliability(p)}
    out["drums.kick"] = {
        "basis": "drummers",
        "n": len(hits_f1),
        "right": round(float(np.mean(hits_f1)), 3),
    }
    if (bass := bass_notes()) is not None:
        out["bassline.notes"] = bass
    return out


def save(measured: dict, path: Path | None = None) -> Path:
    from decomposer.insights import reliability as shown

    path = path or Path(shown.__file__).with_name("reliability.json")
    path.write_text(json.dumps(measured, indent=1, ensure_ascii=False) + "\n")
    return path
