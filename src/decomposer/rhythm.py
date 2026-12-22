"""Shared rhythm vocabulary: grid assignment of hits and the drum-pattern template library.

The templates are the single source of truth for both the PatternMatcher and the synthetic
generator, so eval scenarios and detection can never drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from decomposer.i18n import pick

if TYPE_CHECKING:
    from decomposer.analyzers.drums import DrumHits, HitTrack
    from decomposer.analyzers.grid import Grid

STEPS = 16  # bar steps for pattern work: 16th notes in 4/4
BINARY_LABELS = ("1", "e", "&", "a")
TERNARY_LABELS = ("1", "trip", "let")


@dataclass
class AssignedHits:
    """Hits of one instrument mapped onto the grid at a given subdivision."""

    times: np.ndarray
    velocity: np.ndarray
    beat: np.ndarray  # beat index the hit belongs to (after rounding to the nearest step)
    step: np.ndarray  # subdivision within the beat, 0..sub-1
    delta_beats: np.ndarray  # deviation from the straight grid, in beats
    offset_ms: np.ndarray
    bar: np.ndarray  # bar number, 0 = first full bar
    bar_step: np.ndarray  # 0..sub*beats_per_bar-1
    accent: np.ndarray  # 0..1, how loud against the instrument's loud hits (hit_accents)

    def __len__(self) -> int:
        return len(self.times)


ACCENT_RANGE_DB = 15.0
# A kick measured under a clap reads 10-14 dB softer than the same kick alone (it is what it adds to the band),
# and its false hits, the snare's body, are ~18 dB down.
KICK_ACCENT_RANGE_DB = 30.0


def hit_accents(level_db: np.ndarray, inst: str = "") -> np.ndarray:
    """1 for the loud hits of an instrument, 0 for those 15 dB under them (30 for the kick).

    On real records the kick and the hats leave false snare hits on almost every eighth, 10-15 dB below the
    backbeat (finding 32). Counting how loud a step is, not only whether something was detected, brings the
    pattern back; ghost notes count for the little they are heard.
    """
    if len(level_db) == 0:
        return np.zeros(0)
    loud = float(np.percentile(level_db, 90))
    if inst != "kick":
        return np.clip(1.0 + (level_db - loud) / ACCENT_RANGE_DB, 0.0, 1.0)
    # One section with an extra layer on the kick must not hush it in the rest of the song.
    loud = min(loud, float(np.median(level_db)) + 6.0)
    return np.clip(1.0 + (level_db - loud) / KICK_ACCENT_RANGE_DB, 0.0, 1.0)


def assign(track: HitTrack, grid: Grid, sub: int, inst: str = "") -> AssignedHits:
    if len(track) == 0:
        e = np.array([], dtype=float)
        ei = np.array([], dtype=int)
        return AssignedHits(e, e, ei, ei, e, e, ei, ei, e)
    beat, phase, dur = grid.locate(track.times)
    k = np.rint(phase * sub).astype(int)
    delta = phase - k / sub
    beat = beat + (k == sub)
    k = k % sub
    rel = beat - grid.downbeat_index
    bpb = grid.beats_per_bar
    return AssignedHits(
        times=track.times,
        velocity=track.velocity,
        beat=beat,
        step=k,
        delta_beats=delta,
        offset_ms=delta * dur * 1000.0,
        bar=np.floor_divide(beat - grid.bar_one(), bpb),  # 0 = bar 1 everywhere
        bar_step=(rel % bpb) * sub + k,
        accent=hit_accents(track.level_db, inst),
    )


def assign_all(hits: DrumHits, grid: Grid, sub: int) -> dict[str, AssignedHits]:
    return {inst: assign(tr, grid, sub, inst) for inst, tr in hits.tracks.items()}


def feel_residuals(phases: np.ndarray, weights: np.ndarray) -> tuple[float, float]:
    """Normalised mean distance of hit phases to a binary (16ths) vs ternary (triplet 8ths) grid.

    1.0 means "no better than random phases"; lower is a better fit.
    """
    if len(phases) == 0:
        return 1.0, 1.0
    w = weights / (weights.sum() + 1e-12)
    rb = np.sum(w * np.abs(phases - np.rint(phases * 4) / 4)) / (1 / 16)
    rt = np.sum(w * np.abs(phases - np.rint(phases * 3) / 3)) / (1 / 12)
    return float(rb), float(rt)


def occupancy(
    assigned: AssignedHits, n_bars: int, steps: int, active_bars: np.ndarray
) -> np.ndarray:
    """How present the instrument is on each bar step: share of the active bars with a hit, by its accent."""
    grid = np.zeros((max(n_bars, 1), steps))
    ok = (assigned.bar >= 0) & (assigned.bar < n_bars)
    np.maximum.at(grid, (assigned.bar[ok], assigned.bar_step[ok]), assigned.accent[ok])
    if active_bars.sum() == 0:
        return np.zeros(steps)
    return grid[active_bars].mean(axis=0)


# ---------------------------------------------------------------- template library


# Style families: key -> (English, Spanish) display name. The key is what code compares.
FAMILIES: dict[str, tuple[str, str]] = {
    "electronic": ("electronic", "electrónica"),
    "reggae": ("reggae", "reggae"),
    "urban": ("urban", "urbano"),
    "rock_pop": ("rock/pop", "rock/pop"),
    "pop": ("pop", "pop"),
    "latin": ("latin", "latino"),
    "ternary": ("triplet feel", "ternario"),
}


def family_name(key: str) -> str:
    """The family's name in the current language."""
    return pick(*FAMILIES[key])


@dataclass(frozen=True)
class DrumTemplate:
    key: str
    labels: tuple[str, str]  # (English, Spanish): read `label`, in the current language
    family_key: str  # FAMILIES key
    kick: frozenset[int]
    snare: frozenset[int]
    hihat: frozenset[int] | None  # None: hats are free in this style
    bpm_range: tuple[float, float]
    weights: tuple[float, float, float] = (1.0, 1.0, 0.4)

    @property
    def label(self) -> str:
        return pick(*self.labels)

    @property
    def family(self) -> str:
        return family_name(self.family_key)


def _t(key, label, family, kick, snare, hihat, bpm, weights=(1.0, 1.0, 0.4)) -> DrumTemplate:
    """label: one name for both languages, or (English, Spanish)."""
    return DrumTemplate(
        key,
        (label, label) if isinstance(label, str) else label,
        family,
        frozenset(kick),
        frozenset(snare),
        None if hihat is None else frozenset(hihat),
        bpm,
        weights,
    )


EIGHTHS = range(0, 16, 2)
OFFBEAT_8THS = (2, 6, 10, 14)

TEMPLATES: tuple[DrumTemplate, ...] = (
    _t(
        "four_on_the_floor",
        "Four-on-the-floor (house, disco)",
        "electronic",
        (0, 4, 8, 12),
        (4, 12),
        OFFBEAT_8THS,
        (105, 138),
    ),
    _t(
        "techno",
        ("Techno (steady kick, no clap on 2 and 4)", "Techno (kick constante, sin clap en 2 y 4)"),
        "electronic",
        (0, 4, 8, 12),
        (),
        None,
        (125, 150),
        (1.0, 0.6, 0.0),
    ),
    _t(
        "steppers",
        "Steppers (reggae / dub)",
        "reggae",
        (0, 4, 8, 12),
        (8,),
        None,
        (60, 90),
        (1.0, 1.0, 0.0),
    ),
    _t(
        "dembow",
        ("Dembow (reggaeton)", "Dembow (reggaetón)"),
        "urban",
        (0, 4, 8, 12),
        (3, 6, 11, 14),
        None,
        (85, 105),
        (1.0, 1.2, 0.0),
    ),
    _t("rock_backbeat", "Backbeat (rock / pop)", "rock_pop", (0, 8), (4, 12), EIGHTHS, (80, 180)),
    _t(
        "pop_syncopated",
        ("Syncopated backbeat (pop / funk)", "Backbeat sincopado (pop / funk)"),
        "pop",
        (0, 8, 10),
        (4, 12),
        EIGHTHS,
        (85, 130),
    ),
    _t("half_time", "Half-time (rock / pop)", "rock_pop", (0,), (8,), EIGHTHS, (60, 160)),
    _t(
        "trap",
        ("Trap (half-time, fast hats)", "Trap (half-time, hats rápidos)"),
        "urban",
        (0, 11),
        (8,),
        range(16),
        (120, 170),
        (0.5, 1.0, 0.4),
    ),
    _t(
        "trap_half",
        ("Trap (counted at 70 or 140 BPM)", "Trap (se cuenta a 70 o a 140 BPM)"),
        "urban",
        (0, 8, 11),
        (4, 12),
        range(16),
        (58, 85),
        (0.4, 1.0, 1.0),
    ),
    _t("one_drop", "One drop (reggae)", "reggae", (8,), (8,), None, (60, 90), (1.3, 1.0, 0.0)),
    _t("rockers", "Rockers (reggae)", "reggae", (0, 8), (8,), None, (60, 90), (1.0, 1.0, 0.0)),
    _t(
        "boom_bap",
        "Boom bap (hip hop)",
        "urban",
        (0, 7, 10),
        (4, 12),
        EIGHTHS,
        (80, 102),
    ),
    _t(
        "two_step_dnb",
        "Drum and bass (two-step)",
        "electronic",
        (0, 10),
        (4, 12),
        EIGHTHS,
        (160, 182),
    ),
    _t(
        "bossa",
        "Bossa nova",
        "latin",
        (0, 6, 8, 14),
        (0, 3, 6, 10, 13),
        range(0, 16, 2),
        (100, 150),
        (1.0, 1.2, 0.3),
    ),
    _t(
        "samba",
        "Samba",
        "latin",
        (0, 3, 4, 7, 8, 11, 12, 15),
        (0, 2, 5, 7, 9, 12, 14),
        None,
        (90, 130),
        (1.0, 0.8, 0.0),
    ),
    _t(
        "cumbia",
        "Cumbia",
        "latin",
        (0, 8),
        (4, 12),
        (0, 4, 6, 8, 12, 14),
        (80, 110),
        (1.0, 0.6, 1.2),
    ),
    _t(
        "breakbeat",
        "Breakbeat (amen / jungle)",
        "electronic",
        (0, 2, 10, 11),
        (4, 7, 9, 12, 15),
        None,
        (150, 180),
        (1.0, 1.0, 0.0),
    ),
)

TEMPLATES_BY_KEY = {t.key: t for t in TEMPLATES}


def template_vectors(t: DrumTemplate, steps: int = 16) -> dict[str, np.ndarray | None]:
    out: dict[str, np.ndarray | None] = {}
    for inst, s in (("kick", t.kick), ("snare", t.snare), ("hihat", t.hihat)):
        if s is None:
            out[inst] = None
            continue
        v = np.zeros(steps)
        v[list(s)] = 1.0
        out[inst] = v
    return out


# ---------------------------------------------------------------- template scoring


def occupancy_f1(occ: np.ndarray, tmpl: np.ndarray) -> float:
    hit = float((occ * tmpl).sum())
    o, t = float(occ.sum()), float(tmpl.sum())
    if t == 0:
        return 1.0 if o < 0.5 else max(0.0, 1.0 - o / 4)
    if o == 0:
        return 0.0
    p, r = hit / o, hit / t
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


PRESENT = 0.25  # an instrument whose strongest step is under this has no pattern to speak of


def normalised(occ: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Each instrument against its own strongest step, so a soft snare still shows its backbeat."""
    return {i: v / v.max() if len(v) and v.max() >= PRESENT else v for i, v in occ.items()}


def as_sixteenths(occ: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """A bar in triplets, on the sixteen steps of the templates: a shuffled eighth is still an eighth."""
    out = {}
    for inst, v in occ.items():
        beats = v.reshape(-1, 3)
        out[inst] = np.stack(
            [beats[:, 0], beats[:, 1], beats[:, 2], 0 * beats[:, 0]], axis=1
        ).ravel()
    return out


def score_template(occ: dict[str, np.ndarray], t: DrumTemplate, bpm: float) -> float:
    vecs = template_vectors(t, STEPS)
    num = den = 0.0
    for inst, w in zip(("kick", "snare", "hihat"), t.weights, strict=True):
        v = vecs[inst]
        if v is None or w == 0:
            continue
        num += w * occupancy_f1(occ.get(inst, np.zeros(STEPS)), v)
        den += w
    score = num / den if den else 0.0
    lo, hi = t.bpm_range
    if lo <= bpm <= hi:
        return score
    # The same pattern counted at half or double tempo is less likely to be this style.
    return score * (0.92 if lo <= bpm / 2 <= hi or lo <= bpm * 2 <= hi else 0.85)


def best_template_score(occ: dict[str, np.ndarray], bpm: float) -> tuple[float, DrumTemplate]:
    occ = normalised(occ)
    return max(((score_template(occ, t, bpm), t) for t in TEMPLATES), key=lambda x: x[0])
