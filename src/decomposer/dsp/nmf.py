"""Semi-adaptive NMF drum decomposition (after Dittmar & Gärtner, DAFx 2014).

V ≈ W H with W initialised from generic drum spectra. The drum templates are allowed to adapt to the
actual sounds, but are pulled back towards the prior early on (alpha schedule), and their frequency
support is fixed by zeros in the prior (multiplicative updates never revive a zero). A few free
components absorb everything else (toms, cymbal washes, bass bleed).

Each drum's energy is therefore explained across the whole spectrum: a kick's 200 Hz content is
not mistaken for a snare, which fixed band-splitting cannot avoid.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DRUMS = ("kick", "snare", "hihat")
N_FFT = 2048
HOP = 512
FMAX = 16000.0


@dataclass
class Decomposition:
    activations: dict[str, np.ndarray]  # per drum, frame-rate activation
    frame_s: float
    sources: dict[
        str, np.ndarray
    ]  # Wiener-masked time-domain signal per drum (empty if not requested)


def _lognorm(freqs: np.ndarray, center: float, octaves: float) -> np.ndarray:
    with np.errstate(divide="ignore"):
        d = np.log2(np.maximum(freqs, 1.0) / center)
    return np.exp(-0.5 * (d / octaves) ** 2)


def prior_templates(freqs: np.ndarray) -> np.ndarray:
    kick = _lognorm(freqs, 65.0, 0.7) + 0.05 * _lognorm(freqs, 2500.0, 1.0)
    kick[freqs > 6000] = 0.0
    snare = 0.6 * _lognorm(freqs, 200.0, 0.4) + 0.5 * _lognorm(freqs, 3000.0, 1.3)
    snare[freqs < 90] = 0.0
    hihat = _lognorm(freqs, 10000.0, 0.7)
    hihat[freqs < 2500] = 0.0
    w = np.stack([kick, snare, hihat], axis=1) + 1e-9
    w[freqs > 6000, 0] = 0.0
    w[freqs < 90, 1] = 0.0
    w[freqs < 2500, 2] = 0.0
    return w / w.sum(axis=0, keepdims=True)


def semi_adaptive_nmf(
    v: np.ndarray, w0: np.ndarray, n_free: int = 2, iters: int = 60, seed: int = 0
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    f, t = v.shape
    k_d = w0.shape[1]
    w_free = rng.random((f, n_free)).astype(np.float32) + 0.1
    w = np.concatenate([w0.astype(np.float32), w_free / w_free.sum(0)], axis=1)
    h = np.full((w.shape[1], t), float(v.mean()) + 1e-6, dtype=np.float32)
    eps = np.float32(1e-10)
    ones = np.ones_like(v)
    for it in range(iters):
        wh = w @ h + eps
        h *= (w.T @ (v / wh)) / (w.T @ ones + eps)
        if it >= 5:
            wh = w @ h + eps
            w *= ((v / wh) @ h.T) / (ones @ h.T + eps)
            alpha = (1.0 - it / iters) ** 2
            w[:, :k_d] = alpha * w0 + (1 - alpha) * w[:, :k_d]
            norm = w.sum(axis=0, keepdims=True) + eps
            w /= norm
            h *= norm.T
    return w, h


def decompose_drums(
    x: np.ndarray, sr: int, iters: int = 60, reconstruct: bool = True
) -> Decomposition:
    import librosa

    spec = librosa.stft(x.astype(np.float32), n_fft=N_FFT, hop_length=HOP)
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    band = freqs <= FMAX
    v = np.abs(spec[band]).astype(np.float32)
    w0 = prior_templates(freqs[band])
    w, h = semi_adaptive_nmf(v, w0, iters=iters)

    activations = {n: h[i] for i, n in enumerate(DRUMS)}
    # The free components model whatever is not kick/snare/hats: percussion, stabs, leaked bass.
    activations["other"] = (
        h[len(DRUMS) :].sum(0) if h.shape[0] > len(DRUMS) else np.zeros(h.shape[1])
    )
    if not reconstruct:
        return Decomposition(activations, HOP / sr, {})

    # Wiener masks over the full spectrum (bins above FMAX go to the hats/other components).
    full_w = np.zeros((len(freqs), w.shape[1]), dtype=np.float32)
    full_w[band] = w
    full_w[~band, 2] = w[-1, 2]
    if w.shape[1] > 3:
        full_w[~band, 3:] = w[-1, 3:]
    model = full_w @ h + 1e-10
    sources = {}
    for i, name in enumerate(DRUMS):
        mask = np.outer(full_w[:, i], h[i]) / model
        sources[name] = librosa.istft(spec * mask, hop_length=HOP, length=len(x))
    return Decomposition(activations, HOP / sr, sources)
