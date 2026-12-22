"""Fit the few learned numbers of the analyzers on GTZAN: `decomposer eval fit-key`.

Small on purpose (a linear model that treats the twelve tonics alike): it trains in seconds, says a real
probability, and cannot memorise a record.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from decomposer.analyzers.tonal import PITCHES, key_features
from decomposer.core.graph import AnalyzerSkipped
from decomposer.eval.gtzan import Clip, clips, gtzan_dir, stems_of

L2 = 5e-4


def key_dataset(which: list[Clip]) -> tuple[np.ndarray, np.ndarray, list[Clip]]:
    """(clips, 12 tonics, 36 features), index of the true key, and the clips used."""
    xs, ys, used = [], [], []
    folder = gtzan_dir() / "key_features"
    folder.mkdir(exist_ok=True)
    for c in which:
        truth = c.key()
        if truth is None or not (c.stems_dir / "vocals.flac").exists():
            continue
        f = folder / f"{c.id}.npy"
        if not f.exists():
            s = stems_of(c).stems
            try:
                np.save(f, key_features(*(s[n].mono() for n in ("bass", "other", "vocals")), 44100))
            except AnalyzerSkipped:
                continue
        x = np.load(f)
        tonic, mode = truth.split()
        xs.append([np.roll(x, -pc, axis=1).ravel() for pc in range(12)])
        ys.append(PITCHES.index(tonic) + (12 if mode == "minor" else 0))
        used.append(c)
    return np.asarray(xs), np.asarray(ys), used


def _scores(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    d = x.shape[2]
    return np.concatenate([x @ w[:d], x @ w[d : 2 * d] + w[-1]], axis=1)


def probabilities(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    z = _scores(w, x)
    p = np.exp(z - z.max(axis=1, keepdims=True))
    return p / p.sum(axis=1, keepdims=True)


def fit_key(x: np.ndarray, y: np.ndarray, l2: float = L2) -> np.ndarray:
    from scipy.optimize import minimize

    d, i = x.shape[2], np.arange(len(y))

    def loss(w: np.ndarray) -> tuple[float, np.ndarray]:
        p = probabilities(w, x)
        value = -np.log(p[i, y] + 1e-12).mean() + l2 * float((w[:-1] ** 2).sum())
        p[i, y] -= 1
        p /= len(y)
        grad = np.r_[
            np.einsum("nk,nkd->d", p[:, :12], x) + 2 * l2 * w[:d],
            np.einsum("nk,nkd->d", p[:, 12:], x) + 2 * l2 * w[d:-1],
            p[:, 12:].sum(),
        ]
        return value, grad

    return minimize(loss, np.zeros(2 * d + 1), jac=True, method="L-BFGS-B").x


def save_key_profiles(w: np.ndarray, n: int, path: Path) -> None:
    d = (len(w) - 1) // 2
    path.write_text(
        json.dumps(
            {
                "about": f"decomposer eval fit-key, {n} excerpts (dev halves of GTZAN and GiantSteps+)",
                "major": np.round(w[:d].reshape(3, 12), 4).tolist(),
                "minor": np.round(w[d : 2 * d].reshape(3, 12), 4).tolist(),
                "minor_bias": round(float(w[-1]), 4),
            },
            indent=1,
        )
    )


def fit_and_save() -> dict[str, dict[str, float]]:
    """Fit on the dev half of every key set on this computer, report on each test half, and write the profiles
    the analyzer uses."""
    from decomposer.analyzers import tonal
    from decomposer.eval.datasets import giantsteps, root
    from decomposer.eval.gtzan import MIREX_WEIGHT, key_relation

    sets = {"gtzan": clips()}
    if (root("giantsteps") / "audio").exists():
        sets["giantsteps"] = [c for c in giantsteps() if c.key()]
    train = [key_dataset([c for c in which if c.split == "dev"]) for which in sets.values()]
    x = np.concatenate([t[0] for t in train])
    y = np.concatenate([t[1] for t in train])
    w = fit_key(x, y)
    names = [tonal.key_name(i % 12, "minor" if i >= 12 else "major") for i in range(24)]
    report = {}
    for name, which in sets.items():
        xt, yt, _ = key_dataset([c for c in which if c.split == "test"])
        p = probabilities(w, xt)
        k = p.argmax(axis=1)
        mirex = [MIREX_WEIGHT[key_relation(names[a], names[b])] for a, b in zip(k, yt, strict=True)]
        report[name] = {
            "test": len(yt),
            "exact": round(float(np.mean(k == yt)), 3),
            "mirex": round(float(np.mean(mirex)), 3),
            "said": round(float(p.max(axis=1).mean()), 3),
        }
    save_key_profiles(w, len(y), Path(tonal.__file__).with_name("key_profiles.json"))
    return {"train": {"clips": len(y)}, **report}
