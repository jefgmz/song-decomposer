"""PatternMatcher: what the drums play, in words, for any rhythm; and the name of the pattern when it is a
known one. No name is better than a wrong one: on real records of ten genres, always naming the closest
template called country songs dembow (finding 32)."""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import BaseModel

from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.core.graph import AnalysisContext, Analyzer, AnalyzerConfig, register
from decomposer.core.measure import Measured, clamp01
from decomposer.i18n import pick
from decomposer.rhythm import (
    TEMPLATES,
    AssignedHits,
    as_sixteenths,
    assign_all,
    family_name,
    feel_residuals,
    normalised,
    occupancy,
    score_template,
)


class PatternMatch(BaseModel):
    key: str
    label: str
    family: str
    score: float


class HatRolls(BaseModel):
    count: int
    subdivisions: list[str]


class PatternReport(BaseModel):
    best: Measured[str] | None
    matches: list[PatternMatch]
    dominant: dict[str, list[float]]  # per-instrument occupancy over 16 steps (0..1)
    variation_bars: list[int]  # 1-based bars that depart from the dominant pattern
    active_bars: int
    hat_rolls: HatRolls
    bar_rotation_steps: int  # downbeat correction applied (0 = grid downbeat kept)
    steps_per_beat: int = 4  # 3 when the feel is ternary (shuffle, swing, 12/8)
    beats_per_bar: int = 4
    description: str = ""  # what kick, snare and hats play, for patterns with and without a name


def detect_hat_rolls(times: np.ndarray, beat_s: float) -> HatRolls:
    if len(times) < 4:
        return HatRolls(count=0, subdivisions=[])
    ioi = np.diff(times)
    fast = ioi < 0.75 * beat_s / 4
    rolls, subs = 0, set()
    i = 0
    while i < len(fast):
        if fast[i]:
            j = i
            while j < len(fast) and fast[j]:
                j += 1
            if j - i >= 2:
                rolls += 1
                ratio = beat_s / float(np.median(ioi[i:j]))
                names = min(
                    (
                        (("32nd notes (1/32)", "fusas (1/32)"), 8),
                        (("16th-note triplets", "tresillo de semicorchea"), 6),
                        (("32nd-note triplets", "tresillo de fusa"), 12),
                    ),
                    key=lambda kv: abs(kv[1] - ratio),
                )[0]
                name = pick(*names)
                subs.add(name)
            i = j
        else:
            i += 1
    return HatRolls(count=rolls, subdivisions=sorted(subs))


def _occupancies(
    assigned: dict[str, AssignedHits], n_bars: int, active: np.ndarray, rot: int, steps: int
):
    occ = {}
    for inst, a in assigned.items():
        v = occupancy(a, n_bars, steps, active)
        occ[inst] = np.roll(v, -rot)
    return occ


STEP_ON = 0.5  # of the instrument's strongest step
NAMES = {
    "kick": ("kick", "kick"),
    "snare": ("snare or clap", "caja o clap"),
    "hihat": ("hats", "hats"),
}


def _positions(on: np.ndarray, sub: int) -> str:
    """Steps the way producers count them: 1, 2&, 4a; in triplets 1, 1t, 1l."""
    parts = ("", "e", "&", "a") if sub == 4 else ("", "t", "l")
    return ", ".join(f"{i // sub + 1}{parts[i % sub]}" for i in np.nonzero(on)[0])


def describe(occ: dict[str, np.ndarray], sub: int, beats: int) -> str:
    """ "Kick on 1 and 3, snare or clap on 2 and 4, hats on eighths"."""
    said = []
    for inst, v in normalised(occ).items():
        if inst not in NAMES or v.max(initial=0.0) < 1.0:
            continue
        on = v >= STEP_ON
        at = np.arange(len(v)) % sub
        beat = on[at == 0]
        between = on[at != 0]
        if beat.all() and not between.any():
            where = pick("on every beat", "en todos los tiempos")
        elif beat.all() and between.all():
            where = (
                pick("on every 16th", "en todas las semicorcheas")
                if sub == 4
                else pick("on every triplet", "en todos los tresillos")
            )
        elif sub == 4 and beat.all() and on[at == 2].all() and not on[at % 2 == 1].any():
            where = pick("on eighths", "en corcheas")
        elif sub == 4 and on[at == 2].all() and not on[at != 2].any():
            where = pick("on the offbeats", "en los contratiempos")
        elif sub == 3 and beat.all() and on[at == 2].all() and not on[at == 1].any():
            where = pick("on shuffled eighths", "en corcheas con shuffle")
        elif on.sum() > 0.45 * len(on):
            where = pick("in a dense, syncopated pattern", "con un patrón denso y sincopado")
        else:
            steps = _positions(on, sub).rsplit(", ", 1)
            where = pick("on ", "en ") + pick(" and ", " y ").join(steps)
        said.append(f"{pick(*NAMES[inst])} {where}")
    text = ", ".join(said)
    return text[:1].upper() + text[1:]


class PatternConfig(AnalyzerConfig):
    # Measured against what 200 real drummers played (GMD): below this the name is wrong more often than right.
    name_min_score: float = 0.62
    # A dense template fits any busy kick: it needs a closer match (it called three blues songs samba).
    dense_min_score: float = 0.78
    # Dembow shares its tresillo with samba, cumbia and pop-latin: dance sambas scored it 0.68-0.73, a
    # rendered dembow 0.98 (finding 36). Under this it is described, not named.
    dembow_min_score: float = 0.75
    ternary_margin: float = 0.12  # how much better triplets must explain the hits
    variation_min_diff: int = 2


@register
class PatternMatcher(Analyzer):
    name = "patterns"
    version = "0.3.2"
    requires = ("voices", "grid")
    config_model = PatternConfig
    localized = True  # descriptions and pattern names

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> PatternReport:
        return match_patterns(inputs["voices"], inputs["grid"], self.config)  # type: ignore[arg-type]


def _odd_name(occ: dict[str, np.ndarray], sub: int, beats: int) -> tuple[str, str, str] | None:
    """(key, label, family key) for the patterns that do not live on sixteen steps."""
    occ = normalised(occ)
    empty = np.zeros(sub * beats)
    kick, snare, hat = (occ.get(i, empty) for i in ("kick", "snare", "hihat"))
    on = lambda v, beat: bool(v[beat * sub] >= STEP_ON)  # noqa: E731
    if beats == 3:
        soft = np.maximum(snare, hat)
        if on(kick, 0) and not on(kick, 1) and on(soft, 1) and on(soft, 2):
            return "waltz", pick("Waltz (3/4)", "Vals (3/4)"), "ternary"
        return None
    if sub == 3 and beats == 4:
        if on(snare, 1) and on(snare, 3) and not on(snare, 0) and not on(snare, 2):
            return (
                "shuffle",
                pick("Shuffle (snare on 2 and 4)", "Shuffle (caja en 2 y 4)"),
                "ternary",
            )
        last = [hat[b * 3 + 2] >= STEP_ON for b in (1, 3)]
        if all(last) and on(hat, 0) and not (on(snare, 1) and on(snare, 3)):
            return "swing", "Swing (jazz)", "ternary"
    return None


def match_patterns(hits: DrumHits, grid: Grid, cfg: PatternConfig | None = None) -> PatternReport:
    cfg = cfg or PatternConfig()
    beats = grid.beats_per_bar
    times, vel, _ = hits.union()
    binary, ternary = feel_residuals(grid.locate(times)[1], vel) if len(times) else (0.0, 1.0)
    sub = 3 if ternary < binary - cfg.ternary_margin else 4
    steps = sub * beats
    assigned = assign_all(hits, grid, sub)
    bars = np.concatenate([a.bar for a in assigned.values()]) if assigned else np.array([])
    n_bars = int(bars.max()) + 1 if len(bars) and bars.max() >= 0 else 0
    if n_bars == 0:
        return PatternReport(
            best=None,
            matches=[],
            dominant={},
            variation_bars=[],
            active_bars=0,
            hat_rolls=HatRolls(count=0, subdivisions=[]),
            bar_rotation_steps=0,
            beats_per_bar=beats,
        )
    counts = np.zeros(n_bars)
    for a in assigned.values():
        ok = (a.bar >= 0) & (a.bar < n_bars)
        np.add.at(counts, a.bar[ok], 1)
    active = counts >= 3
    occ = _occupancies(assigned, n_bars, active, 0, steps)
    shape = normalised(occ)

    ranked: list[tuple[float, str, str, str]] = []
    if beats == 4:
        on16 = shape if sub == 4 else as_sixteenths(shape)
        ranked = sorted(
            ((score_template(on16, t, grid.bpm), t.key, t.label, t.family_key) for t in TEMPLATES),
            reverse=True,
        )
    odd = _odd_name(occ, sub, beats)
    # Reggae and urban patterns played in triplets keep their name; the rest is shuffle or swing.
    keeps = ranked and ranked[0][0] >= 0.75 and ranked[0][3] in ("reggae", "urban")
    if odd is not None and not keeps:
        ranked = [(0.8, *odd), *ranked]

    # Variations: bars whose kick+snare differ from the dominant pattern.
    dominant = {inst: (v >= STEP_ON).astype(int) for inst, v in shape.items()}
    variations = []
    for b in np.nonzero(active)[0]:
        diff = 0
        for inst in ("kick", "snare"):
            if inst not in assigned:
                continue
            a = assigned[inst]
            row = np.zeros(steps, dtype=int)
            row[a.bar_step[(a.bar == b) & (a.accent >= 0.3)]] = 1
            diff += int(np.abs(row - dominant[inst]).sum())
        if diff >= cfg.variation_min_diff:
            variations.append(int(b) + 1)

    best = None
    dense = {t.key for t in TEMPLATES if len(t.kick) + len(t.snare) >= 9}
    ranked = [r for r in ranked if r[1] not in dense or r[0] >= cfg.dense_min_score]
    ranked = [r for r in ranked if r[1] != "dembow" or r[0] >= cfg.dembow_min_score]
    if ranked and ranked[0][0] >= cfg.name_min_score:
        score, key, label, _ = ranked[0]
        rival = ranked[1][0] if len(ranked) > 1 else 0.0
        best = Measured(
            value=key,
            confidence=clamp01(
                name_probability(score, score - rival) * (0.5 + 0.5 * grid.tempo_confidence)
            ),
            note=label,
        )
    return PatternReport(
        best=best,
        matches=[
            PatternMatch(key=k, label=label, family=family_name(f), score=round(s, 3))
            for s, k, label, f in ranked[:3]
        ],
        dominant={inst: [round(float(x), 2) for x in v] for inst, v in occ.items()},
        variation_bars=variations,
        active_bars=int(active.sum()),
        hat_rolls=detect_hat_rolls(hits.get("hihat").times, 60.0 / grid.bpm),
        bar_rotation_steps=0,
        steps_per_beat=sub,
        beats_per_bar=beats,
        description=describe(occ, sub, beats),
    )


def name_probability(score: float, margin: float) -> float:
    """Probability that someone who saw every hit written down would give it this name. On 120 real drummers
    names with a score of 0.62-0.70 were right 61% of the time, and 71% up to 0.80 (finding 32)."""
    return clamp01(0.60 + 0.9 * (score - 0.65) + 0.3 * margin)
