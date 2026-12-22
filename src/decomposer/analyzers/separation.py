"""Source separation behind one contract, with swappable backends.

- passthrough: the input already is a drum stem (quality 1.0).
- hpss: harmonic/percussive split + low-pass for bass. Pure DSP, rough (quality 0.6).
- demucs: neural separation (optional extra `separation`), quality 0.85.
"""

from __future__ import annotations

import gc
import importlib.util
import logging
import random
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from decomposer.audio import Audio
from decomposer.core.graph import AnalysisContext, Analyzer, AnalyzerConfig, register
from decomposer.dsp.onsets import bandpass

log = logging.getLogger(__name__)


@dataclass
class Stems:
    stems: dict[str, Audio]
    backend: str
    quality: float  # prior on stem cleanliness, multiplies downstream confidences

    def get(self, name: str) -> Audio | None:
        return self.stems.get(name)

    @property
    def is_drum_only_input(self) -> bool:
        return self.backend == "passthrough"


def demucs_available() -> bool:
    return importlib.util.find_spec("demucs") is not None


class SeparationConfig(AnalyzerConfig):
    backend: Literal["auto", "passthrough", "hpss", "demucs"] = "auto"
    demucs_model: str = "htdemucs"
    device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    hpss_percussive_margin: float = 2.0


@register
class Separation(Analyzer):
    name = "separation"
    version = "0.1.1"
    config_model = SeparationConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> Stems:
        cfg: SeparationConfig = self.config  # type: ignore[assignment]
        backend = cfg.backend
        if backend == "auto":
            backend = "demucs" if demucs_available() else "hpss"
        if backend == "passthrough":
            return Stems({"drums": ctx.audio}, "passthrough", 1.0)
        if backend == "hpss":
            return _hpss(ctx.audio, cfg.hpss_percussive_margin)
        return _demucs(ctx.audio, cfg.demucs_model, cfg.device)


def _hpss(audio: Audio, margin: float) -> Stems:
    import librosa

    drums, harmonic = [], []
    for ch in audio.samples:
        spec = librosa.stft(ch, n_fft=2048, hop_length=512)
        h, p = librosa.decompose.hpss(spec, margin=(1.0, margin))
        drums.append(librosa.istft(p, hop_length=512, length=len(ch)))
        harmonic.append(librosa.istft(h, hop_length=512, length=len(ch)))
    harm = np.asarray(harmonic, dtype=np.float32)
    bass = np.asarray([bandpass(h, audio.sr, 0, 180.0) for h in harm], dtype=np.float32)
    return Stems(
        {
            "drums": Audio(np.asarray(drums, dtype=np.float32), audio.sr),
            "bass": Audio(bass, audio.sr),
            "other": Audio(harm - bass, audio.sr),
        },
        "hpss",
        0.6,
    )


def _resolve_device(requested: str) -> str:
    import torch

    if requested != "auto":
        return requested
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _demucs(audio: Audio, model_name: str, device: str) -> Stems:
    import torch
    from demucs.apply import apply_model

    from decomposer.core.weights import load_demucs

    model = load_demucs(model_name)
    model.eval()
    x = audio.resampled(model.samplerate).samples
    if x.shape[0] == 1:
        x = np.repeat(x, 2, axis=0)
    wav = torch.from_numpy(np.ascontiguousarray(x[:2]))
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std

    sources, samplerate = model.sources, model.samplerate
    dev = _resolve_device(device)
    # apply_model shifts the input by a random offset. Seeded: the same file must give the same stems,
    # or a report that sits on a threshold changes from one run to the next (finding 25).
    state = random.getstate()
    random.seed(0)
    try:
        with torch.no_grad():
            out = apply_model(model, wav[None], device=dev, shifts=1, split=True, overlap=0.25)[0]
    except (RuntimeError, NotImplementedError) as e:
        if dev == "cpu":
            raise
        log.warning("demucs failed on %s (%s); retrying on CPU", dev, e)
        with torch.no_grad():
            out = apply_model(model, wav[None], device="cpu", shifts=1, split=True, overlap=0.25)[0]
    finally:
        random.setstate(state)
    out = (out * std + mean).cpu().numpy().astype(np.float32)
    # PyTorch keeps the GPU memory it used (gigabytes) for the next call. In the app that starves the
    # rest of the analysis into swap, song after song.
    del model, wav
    gc.collect()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()
    elif torch.cuda.is_available():
        torch.cuda.empty_cache()

    stems = {
        name: Audio(src, samplerate).resampled(audio.sr)
        for name, src in zip(sources, out, strict=True)
    }
    return Stems(stems, f"demucs:{model_name}", 0.85)
