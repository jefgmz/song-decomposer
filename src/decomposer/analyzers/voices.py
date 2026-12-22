"""DrumVoices: split the snare class into the backbeat voice (snare / clap) and percussion.

The onset detector's "snare" band (200 Hz - 3 kHz) catches everything mid-range in the drum stem: the
clap, but also congas, rims, toms, shakers' bodies and synth stabs that a separator leaves there. In a
tech house track that is 2,000-3,000 hits, and every one of them that is not the clap pollutes the
snare's placement, its ghost-note count and the pattern match.

Two questions, answered with different evidence:

1. *Which hits sound alike?* Timbre clustering (spectral shape above 250 Hz, noisiness, decay),
   measured on the original drum stem. Level is removed from the features, so ghost notes and
   accents of one drum stay together.
2. *Which group plays the snare's role?* Not timbre: a rim is the snare in a one drop and a
   percussion answer in tech house. The snare is the group that best fills the snare steps of a
   known pattern (`rhythm.TEMPLATES`, the single source of truth). Groups that sound like it
   (velocity layers, ghost notes) join it; the rest is percussion.

When the timbres do not form clear groups, nothing is split: a wrong split is worse than none.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.signal import butter, sosfiltfilt
from scipy.signal.windows import tukey

from decomposer.analyzers.drums import DrumHits, HitTrack
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.separation import Stems
from decomposer.core.graph import AnalysisContext, Analyzer, AnalyzerConfig, Text, register
from decomposer.rhythm import TEMPLATES, assign, occupancy_f1, score_template, template_vectors

VOICED_INSTRUMENTS: tuple[str, ...] = ("kick", "snare", "hihat", "perc")

BANDS_HZ: tuple[tuple[float, float], ...] = (
    (250.0, 600.0),
    (600.0, 1200.0),
    (1200.0, 2500.0),
    (2500.0, 5000.0),
    (5000.0, 10000.0),
)


class VoicesConfig(AnalyzerConfig):
    window_ms: float = 50.0
    max_k: int = 5
    min_cluster_frac: float = 0.03
    min_cluster_hits: int = 8
    silhouette_min: float = 0.25  # below this the timbres do not form groups: no split
    merge_z: float = 1.5  # centroid distance (FEATURE_UNITS) under which a group joins the snare
    role_min: float = 0.3  # snare F1 of the best template: some group must really play the part
    silhouette_sample: int = 1500
    max_levels: int = 3  # depth of the timbre tree
    # Past max_levels a leaf is split further only when a child plays the snare role better than the
    # best leaf so far: a clap can stay glued to a busy loop at depth 3 (Low Tide), while splitting
    # every leaf deeper breaks claps into velocity layers that each fit worse (finding 20).
    role_refine_levels: int = 2
    # Grouping percussion for the report only (no role depends on it): looser than merge_z, because
    # the timbre tree splits one sound by velocity and context into several leaves.
    perc_merge_z: float = 2.5
    merge_fit_tol: float = 0.02  # a similar-sounding group joins the snare if the fit drops < this


@dataclass
class VoiceGroup:
    role: str  # "snare" | "perc"
    hits: int
    centroid_hz: float
    noisiness: float  # log10 spectral flatness 600 Hz - 8 kHz (0 = white noise)
    role_score: float  # best template fit with this group as the snare part (0..1)
    occupancy: list[float]  # per 16th of the bar: fraction of bars with a hit (the group's pattern)


@dataclass
class VoiceSplit:
    k: int
    silhouette: float
    groups: list[VoiceGroup]
    note: Text | str  # why the split stopped, in both languages (core.graph.Text)


# ---------------------------------------------------------------- features


def hit_features(x: np.ndarray, sr: int, times: np.ndarray, window_ms: float = 50.0) -> np.ndarray:
    """(n, 7) level-independent timbre features: 5 band-shape values, log flatness, decay."""
    n = int(window_ms / 1000 * sr)
    nfft = 1 << int(np.ceil(np.log2(n)))
    w = tukey(n, 0.3)
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    masks = [(freqs >= lo) & (freqs < hi) for lo, hi in BANDS_HZ]
    flat_mask = (freqs >= 600) & (freqs < 8000)
    sos = butter(4, [600, 8000], btype="bandpass", fs=sr, output="sos")
    xb = sosfiltfilt(sos, x) ** 2
    early = int(0.02 * sr)
    out = np.zeros((len(times), len(BANDS_HZ) + 2))
    eps = 1e-12
    for j, t in enumerate(times):
        i = max(0, int(round(t * sr)))
        seg = x[i : i + n]
        if len(seg) < n:
            seg = np.pad(seg, (0, n - len(seg)))
        spec = np.abs(np.fft.rfft(seg * w, nfft)) ** 2 + eps
        lb = 10 * np.log10([spec[m].sum() for m in masks])
        out[j, : len(BANDS_HZ)] = lb - lb.mean()
        s = spec[flat_mask]
        out[j, -2] = np.log10(np.exp(np.mean(np.log(s))) / np.mean(s))
        e1 = xb[i : i + early].sum() + eps
        e2 = xb[i + early : i + n].sum() + eps
        out[j, -1] = 10 * np.log10(e2 / e1)
    return out


# Fixed, physical feature units: one unit = 6 dB of band shape or decay, 0.1 of log flatness.
# Scaling by the data's own spread fails: one very different voice (a conga 50 dB below the clap
# above 600 Hz) inflates the spread and squeezes clap vs rim together (finding 19). Fixed units
# also give `merge_z` the same meaning in every track.
FEATURE_UNITS = np.array([6.0] * len(BANDS_HZ) + [0.1, 6.0])


def scale_features(f: np.ndarray) -> np.ndarray:
    return (f - np.median(f, axis=0)) / FEATURE_UNITS


# ---------------------------------------------------------------- clustering


def kmeans(z: np.ndarray, k: int, seed: int = 0, iters: int = 50, n_init: int = 4) -> np.ndarray:
    """Deterministic k-means++ (best of n_init by inertia). Returns labels."""
    rng = np.random.default_rng(seed)
    best, best_inertia = None, np.inf
    for _ in range(n_init):
        c = [z[rng.integers(len(z))]]
        for _ in range(1, k):
            d = np.min([np.sum((z - ci) ** 2, axis=1) for ci in c], axis=0)
            c.append(
                z[rng.choice(len(z), p=d / d.sum())] if d.sum() > 0 else z[rng.integers(len(z))]
            )
        cent = np.array(c)
        for _ in range(iters):
            lab = np.argmin(((z[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
            new = np.array([z[lab == i].mean(0) if np.any(lab == i) else cent[i] for i in range(k)])
            if np.allclose(new, cent):
                break
            cent = new
        inertia = float(((z - cent[lab]) ** 2).sum())
        if inertia < best_inertia:
            best, best_inertia = lab, inertia
    return best  # type: ignore[return-value]


def silhouette(z: np.ndarray, lab: np.ndarray, sample: int, seed: int = 0) -> float:
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(z), size=min(sample, len(z)), replace=False)
    zs, ls = z[idx], lab[idx]
    d = np.sqrt(((zs[:, None, :] - zs[None]) ** 2).sum(-1))
    ks = np.unique(ls)
    if len(ks) < 2:
        return 0.0
    mean_to = np.stack([d[:, ls == c].mean(1) for c in ks], axis=1)  # (m, k)
    own = np.searchsorted(ks, ls)
    counts = np.array([(ls == c).sum() for c in ks])
    a = mean_to[np.arange(len(zs)), own] * counts[own] / np.maximum(counts[own] - 1, 1)
    mean_to[np.arange(len(zs)), own] = np.inf
    b = mean_to.min(1)
    s = (b - a) / np.maximum(np.maximum(a, b), 1e-9)
    return float(np.mean(s))


def choose_clusters(z: np.ndarray, cfg: VoicesConfig) -> tuple[np.ndarray, float]:
    """Best labelling by silhouette among k = 2..max_k with no tiny groups; k=1 if none is clear."""
    n = len(z)
    min_size = max(cfg.min_cluster_hits, int(cfg.min_cluster_frac * n))
    best_lab, best_s = np.zeros(n, dtype=int), -1.0
    for k in range(2, cfg.max_k + 1):
        if n < k * min_size:
            break
        lab = kmeans(z, k)
        if np.bincount(lab, minlength=k).min() < min_size:
            continue
        s = silhouette(z, lab, cfg.silhouette_sample)
        if s > best_s:
            best_lab, best_s = lab, s
    if best_s < cfg.silhouette_min:
        return np.zeros(n, dtype=int), max(best_s, 0.0)
    return best_lab, best_s


# ---------------------------------------------------------------- roles


@dataclass
class RoleContext:
    """What the rest of the kit plays, over the bars where the drums play (shared by all groups)."""

    grid: Grid
    bars: np.ndarray  # bar numbers with drums
    kick: np.ndarray  # (16,) occupancy
    hihat: np.ndarray  # (16,) occupancy

    @classmethod
    def build(cls, hits: DrumHits, pool: HitTrack, grid: Grid) -> RoleContext:
        bars = np.unique(
            np.concatenate(
                [assign(t, grid, 4).bar for t in (hits.get("kick"), hits.get("hihat"), pool)]
            )
        )
        bars = bars[bars >= 0]
        ctx = cls(grid, bars, np.zeros(16), np.zeros(16))
        ctx.kick = ctx.occupancy(hits.get("kick"), None)[0]
        ctx.hihat = ctx.occupancy(hits.get("hihat"), None)[0]
        return ctx

    def occupancy(self, track: HitTrack, lab: np.ndarray | None) -> np.ndarray:
        """(k, 16): fraction of the drum bars in which each group hits each 16th of the bar."""
        lab = np.zeros(len(track), dtype=int) if lab is None else lab
        k = int(lab.max() + 1) if len(lab) else 1
        occ = np.zeros((k, 16))
        if len(self.bars) == 0 or len(track) == 0:
            return occ
        a = assign(track, self.grid, 4)
        ok = np.isin(a.bar, self.bars)
        for g in range(k):
            m = ok & (lab == g)
            for st in range(16):
                occ[g, st] = len(np.unique(a.bar[m & (a.bar_step == st)])) / len(self.bars)
        return occ


def role_scores(occ: np.ndarray, ctx: RoleContext) -> tuple[np.ndarray, np.ndarray]:
    """Per group: (fit, snare_f1). The snare is the group that, played as the snare part with the
    track's own kick and hats, best forms a known pattern (rhythm.score_template, the matcher's own
    score). Judging the group alone fails both ways: coverage picks a busy shaker that also covers
    the dembow steps; contrast picks a perc on 1 and 3 that looks like a half-time snare while the
    kick plays four on the floor (finding 19). snare_f1 is the group's fit to that template's snare
    steps, used to require that some group really plays the part.
    """
    fits, f1s = [], []
    for o in occ:
        best, best_f1 = -1.0, 0.0
        for t in TEMPLATES:
            if not t.snare:
                continue
            sc = score_template({"kick": ctx.kick, "snare": o, "hihat": ctx.hihat}, t, ctx.grid.bpm)
            if sc > best:
                best, best_f1 = sc, occupancy_f1(o, template_vectors(t)["snare"])  # type: ignore[arg-type]
        fits.append(best)
        f1s.append(best_f1)
    return np.array(fits), np.array(f1s)


def split_voices(
    hits: DrumHits, grid: Grid, x: np.ndarray, sr: int, cfg: VoicesConfig | None = None
) -> tuple[DrumHits, VoiceSplit]:
    """Timbre tree, then roles.

    1. Split the pool recursively (every branch, not only the snare's) until the timbres stop
       forming clear groups: the leaves are the track's mid-band voices. Splitting only the snare
       branch left a clap glued to a busy loop of similar timbre inside a "perc" group.
    2. The snare is the leaf that, as the snare part with the track's kick and hats, best forms a
       known pattern.
    3. Leaves that sound like it (within `merge_z`) join it only if the pattern fit does not drop:
       ghost notes and velocity layers stay, a loop that shares its timbre does not.
    """
    cfg = cfg or VoicesConfig()
    # Pool: what the detector called snare plus the mid-band hits it gave to another instrument.
    pool = _merge(hits.get("snare"), hits.get("perc"))
    from_detector_perc = np.isin(pool.times, hits.get("perc").times)
    keep_all = DrumHits(
        {**hits.tracks, "perc": hits.get("perc")}, hits.method, hits.quality, list(hits.notes)
    )
    if len(pool) < 2 * cfg.min_cluster_hits:
        return keep_all, VoiceSplit(
            1, 0.0, [], Text("too few hits in the snare class", "pocos golpes en la clase snare")
        )

    ctx = RoleContext.build(hits, pool, grid)
    feats = hit_features(x, sr, pool.times, cfg.window_ms)
    z = scale_features(feats)
    top_lab, top_sil = choose_clusters(z, cfg)
    leaves = _leaves(z, np.arange(len(pool)), cfg, 0)
    if len(leaves) == 1:
        return keep_all, VoiceSplit(
            1, top_sil, [], Text("no clear timbre groups", "timbres sin grupos claros")
        )

    def fit_of(idx: np.ndarray) -> tuple[float, float, np.ndarray]:
        occ = ctx.occupancy(_subset(pool, idx), None)
        fit, f1 = role_scores(occ, ctx)
        return float(fit[0]), float(f1[0]), occ[0]

    scored = [fit_of(idx) for idx in leaves]
    leaves, scored = _refine_for_role(z, leaves, scored, fit_of, cfg)
    best = int(np.argmax([sc[0] for sc in scored]))
    if scored[best][1] < cfg.role_min:
        return keep_all, VoiceSplit(
            len(leaves),
            top_sil,
            [],
            Text("no group plays the snare's role", "ningún grupo cumple el rol de snare"),
        )

    snare = leaves[best]
    fit = scored[best][0]
    cent = z[snare].mean(0)

    def dist(i: int) -> float:
        return float(np.linalg.norm(z[leaves[i]].mean(0) - cent))

    joined = {best}
    for i in sorted((i for i in range(len(leaves)) if i != best), key=dist):
        if dist(i) >= cfg.merge_z:
            break
        cand = np.concatenate([snare, leaves[i]])
        cand_fit = fit_of(cand)[0]
        if cand_fit >= fit - cfg.merge_fit_tol:
            snare, fit = cand, max(fit, cand_fit)
            joined.add(i)

    is_snare = np.zeros(len(pool), dtype=bool)
    is_snare[snare] = True
    s_fit, _, s_occ = fit_of(snare)
    groups = [_group("snare", feats[snare], s_fit, s_occ)]
    for idx in _merge_alike(z, [leaves[i] for i in range(len(leaves)) if i not in joined], cfg):
        p_fit, _, p_occ = fit_of(idx)
        groups.append(_group("perc", feats[idx], p_fit, p_occ))
    tracks = {
        **hits.tracks,
        "snare": _subset(pool, np.nonzero(is_snare)[0]),
        "perc": _subset(pool, np.nonzero(~is_snare)[0]),
    }
    notes = list(hits.notes)
    moved = int((~is_snare & ~from_detector_perc).sum())
    if moved:
        notes.append(
            Text(
                f"snare: {moved} hits with another timbre and no backbeat role moved to percussion",
                f"snare: {moved} golpes con otro timbre y sin rol de backbeat pasaron a percusión",
            )
        )
    split = VoiceSplit(int(top_lab.max() + 1), top_sil, groups, "")
    return DrumHits(tracks, hits.method, hits.quality, notes), split


def _merge_alike(z: np.ndarray, parts: list[np.ndarray], cfg: VoicesConfig) -> list[np.ndarray]:
    """Agglomerate percussion leaves that sound alike: the tree splits one sound across branches."""
    parts = [p for p in parts if len(p)]
    while len(parts) > 1:
        cents = np.array([z[p].mean(0) for p in parts])
        d = np.sqrt(((cents[:, None] - cents[None]) ** 2).sum(-1))
        np.fill_diagonal(d, np.inf)
        i, j = np.unravel_index(int(np.argmin(d)), d.shape)
        if d[i, j] >= cfg.perc_merge_z:
            break
        parts[i] = np.concatenate([parts[i], parts[j]])
        parts.pop(j)
    return sorted(parts, key=len, reverse=True)


def _leaves(z: np.ndarray, idx: np.ndarray, cfg: VoicesConfig, depth: int) -> list[np.ndarray]:
    """Recursive timbre split: a branch stops when it has no clear sub-groups or is too small."""
    if depth >= cfg.max_levels or len(idx) < 2 * cfg.min_cluster_hits:
        return [idx]
    lab, _ = choose_clusters(z[idx], cfg)
    if lab.max() == 0:
        return [idx]
    out: list[np.ndarray] = []
    for g in range(int(lab.max() + 1)):
        out += _leaves(z, idx[lab == g], cfg, depth + 1)
    return out


def _refine_for_role(z, leaves, scored, fit_of, cfg: VoicesConfig):
    """Split leaves past the tree depth, keeping a split only if a child beats the best role fit."""
    for _ in range(cfg.role_refine_levels):
        best_fit = max(sc[0] for sc in scored)
        changed = False
        out_l, out_s = [], []
        for idx, sc in zip(leaves, scored, strict=True):
            lab = (
                choose_clusters(z[idx], cfg)[0]
                if len(idx) >= 2 * cfg.min_cluster_hits
                else np.zeros(len(idx), dtype=int)
            )
            if lab.max() > 0:
                kids = [idx[lab == g] for g in range(int(lab.max() + 1))]
                kid_s = [fit_of(k) for k in kids]
                if max(k[0] for k in kid_s) > best_fit:
                    out_l += kids
                    out_s += kid_s
                    changed = True
                    continue
            out_l.append(idx)
            out_s.append(sc)
        leaves, scored = out_l, out_s
        if not changed:
            break
    return leaves, scored


def _subset(track: HitTrack, idx: np.ndarray) -> HitTrack:
    return HitTrack(track.times[idx], track.level_db[idx], track.velocity[idx])


def _group(role: str, f: np.ndarray, score: float, occ: np.ndarray) -> VoiceGroup:
    return VoiceGroup(
        occupancy=[round(float(v), 2) for v in occ],
        role=role,
        hits=len(f),
        centroid_hz=_centroid_hz(f),
        noisiness=round(float(np.median(f[:, -2])), 3),
        role_score=round(float(score), 3),
    )


def _merge(a: HitTrack, b: HitTrack) -> HitTrack:
    t = np.concatenate([a.times, b.times])
    order = np.argsort(t)
    return HitTrack(
        t[order],
        np.concatenate([a.level_db, b.level_db])[order],
        np.concatenate([a.velocity, b.velocity])[order],
    )


def _centroid_hz(f: np.ndarray) -> float:
    """Band-energy centroid from the level-free band shape (for the report)."""
    mids = np.array([np.sqrt(lo * hi) for lo, hi in BANDS_HZ])
    p = 10 ** (np.median(f[:, : len(BANDS_HZ)], axis=0) / 10)
    return round(float((mids * p).sum() / p.sum()), 0)


# ---------------------------------------------------------------- analyzer


@register
class DrumVoices(Analyzer):
    name = "voices"
    version = "0.7.0"
    requires = ("separation", "drums", "grid")
    config_model = VoicesConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> DrumHits:
        stems: Stems = inputs["separation"]
        drums = stems.get("drums")
        x = drums.mono() if drums is not None else ctx.audio.mono()
        sr = drums.sr if drums is not None else ctx.audio.sr
        voiced, split = split_voices(inputs["drums"], inputs["grid"], x, sr, self.config)  # type: ignore[arg-type]
        voiced.voice_split = split
        return voiced
