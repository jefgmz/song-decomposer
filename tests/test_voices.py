import numpy as np

from decomposer.analyzers.drums import detect_drums
from decomposer.analyzers.grid import fit_grid
from decomposer.analyzers.voices import RoleContext, role_scores, split_voices
from decomposer.eval.metrics import onset_score
from decomposer.eval.synth import SCENARIOS, generate, render


def _split(name: str):
    perf = generate(SCENARIOS[name])
    r = render(perf)
    x, sr = r.drums.mono(), r.drums.sr
    raw = detect_drums(x, sr)
    grid = fit_grid(raw, r.drums.duration, mix=x, sr=sr)
    voiced, split = split_voices(raw, grid, x, sr)
    return perf, grid, voiced, split


def test_tech_house_percussion_is_split_from_the_clap():
    perf, _, voiced, _ = _split("tech_house_perc")
    snare = onset_score(voiced.get("snare").times, perf.times("snare"))
    perc = onset_score(voiced.get("perc").times, perf.times("perc"))
    assert snare.f1 >= 0.95  # the clap alone: congas and rims are out
    assert perc.f1 >= 0.9


def test_one_drop_rim_keeps_the_snare_role():
    """Role, not timbre: the same rim is percussion in tech house and the snare in a one drop."""
    perf, _, voiced, _ = _split("one_drop_shuffle")
    assert len(voiced.get("perc")) == 0
    assert onset_score(voiced.get("snare").times, perf.times("snare")).f1 >= 0.95


def test_role_prefers_a_backbeat_over_a_busy_loop_that_covers_the_dembow_steps():
    _, grid, _, _ = _split("tech_house_mix")
    four = np.zeros(16)
    four[[0, 4, 8, 12]] = 1.0
    hats = np.zeros(16)
    hats[[2, 6, 10, 14]] = 1.0
    ctx = RoleContext(grid, np.arange(16), four, hats)
    clap = np.zeros(16)
    clap[[4, 12]] = 0.9
    loop = np.full(16, 0.8)  # a 16th-note shaker: on the dembow steps (3, 6, 11, 14) and everywhere
    perc_13 = np.zeros(16)
    perc_13[[0, 8]] = 0.9  # on 1 and 3 over a four-on-the-floor kick: not a half-time snare
    fit, _ = role_scores(np.stack([clap, loop, perc_13]), ctx)
    assert int(np.argmax(fit)) == 0


def test_a_leaf_past_the_tree_depth_splits_only_when_a_child_plays_the_snare_better():
    from decomposer.analyzers.voices import VoicesConfig, _refine_for_role

    rng = np.random.default_rng(0)
    z = np.concatenate([rng.normal(0, 0.1, (60, 7)), rng.normal(3, 0.1, (60, 7))])
    leaf, other = np.arange(120), np.arange(120, 140)
    z = np.concatenate([z, rng.normal(-3, 0.1, (20, 7))])
    clap = set(range(60))

    def fit_of(idx):  # the first timbre is the clap: alone it fits a pattern best
        share = len(clap.intersection(idx.tolist())) / len(idx)
        return (0.5 + 0.4 * share if share in (0.0, 1.0) else 0.65, 0.5, np.zeros(16))

    cfg = VoicesConfig()
    leaves, scored = _refine_for_role(z, [leaf, other], [fit_of(leaf), fit_of(other)], fit_of, cfg)
    assert any(set(lv.tolist()) == clap for lv in leaves)

    no_gain = lambda idx: (0.6, 0.5, np.zeros(16))  # noqa: E731
    leaves, _ = _refine_for_role(z, [leaf, other], [no_gain(leaf), no_gain(other)], no_gain, cfg)
    assert len(leaves) == 2
