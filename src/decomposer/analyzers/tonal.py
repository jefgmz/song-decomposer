"""Key (with Camelot code for DJs) and loudness (LUFS, true peak, LRA, PLR)."""

from __future__ import annotations

import functools
import json
from importlib import resources
from typing import Any

import numpy as np
from pydantic import BaseModel
from scipy.signal import resample_poly

from decomposer.analyzers.separation import Stems
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    Text,
    register,
)
from decomposer.core.measure import Measured

PITCHES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
CAMELOT_MAJOR = (8, 3, 10, 5, 12, 7, 2, 9, 4, 11, 6, 1)
CAMELOT_MINOR = (5, 12, 7, 2, 9, 4, 11, 6, 1, 8, 3, 10)


class KeyReport(BaseModel):
    key: Measured[str]
    camelot: str
    alternatives: list[str]


def key_name(pc: int, mode: str) -> str:
    return f"{PITCHES[pc]} {'major' if mode == 'major' else 'minor'}"


def camelot(pc: int, mode: str) -> str:
    return f"{CAMELOT_MAJOR[pc]}B" if mode == "major" else f"{CAMELOT_MINOR[pc]}A"


def with_bass_support(
    key: KeyReport, bass_key: str | None, bass_confidence: float | None = None
) -> KeyReport:
    """The key to report, with the one the bassline implies first among the alternatives when it is another.

    The bass used to override an unsure key. The learned profiles already hear the bass stem, and letting it
    decide, always or only between the first two candidates, loses as many as it wins (finding 33).
    """
    if bass_key is None or bass_key == key.key.value:
        return key
    others = [bass_key, *(a for a in key.alternatives if a != bass_key)][:2]
    # Written when the report is built (not cached): read in the current language.
    pointed = Text(f"the bass points to {bass_key}", f"el bajo apunta a {bass_key}")
    note = str(pointed) if key.key.confidence < 0.5 else key.key.note
    return key.model_copy(
        update={"alternatives": others, "key": key.key.model_copy(update={"note": note})}
    )


@functools.lru_cache(maxsize=1)
def _profiles() -> tuple[np.ndarray, np.ndarray, float]:
    """(major, minor, minor bias): what each pitch class above the tonic says, for each of the three views of
    `key_features`. Fitted by eval/fit.py on real records with annotated keys."""
    text = resources.files("decomposer.analyzers").joinpath("key_profiles.json").read_text()
    d = json.loads(text)
    return np.asarray(d["major"]), np.asarray(d["minor"]), float(d["minor_bias"])


def _chroma_profile(x: np.ndarray) -> np.ndarray:
    import librosa

    # norm=None: each frame counts by its energy. Normalised frames (librosa's default) gave reverb tails
    # and separation residue more say than the music (finding 25).
    chroma = librosa.feature.chroma_stft(y=x, sr=22050, n_fft=4096, hop_length=2048, norm=None)
    # Magnitude rather than power, so a loud drop does not silence the rest of the song.
    return np.sqrt(chroma).sum(axis=1)


def key_features(bass: np.ndarray, other: np.ndarray, vocals: np.ndarray, sr: int) -> np.ndarray:
    """(3, 12): pitch classes of everything but the drums, of the harmony, and of the bass alone."""
    import librosa

    bass, other, vocals = (
        librosa.resample(x, orig_sr=sr, target_sr=22050) if sr != 22050 else x
        for x in (bass, other, vocals)
    )
    everything, harmony = _chroma_profile(bass + other + vocals), _chroma_profile(bass + other)
    if everything.sum() <= 0:
        raise AnalyzerSkipped(
            "no harmonic content to estimate the key",
            "no hay contenido armónico para estimar la tonalidad",
        )
    low = _chroma_profile(bass)
    # A bass stem that is almost silent holds only residue.
    weight = min(1.0, 3 * low.sum() / (low.sum() + harmony.sum() + 1e-12))

    def shape(v: np.ndarray) -> np.ndarray:
        v = v - v.mean()
        return v / (np.linalg.norm(v) + 1e-12)

    return np.stack([shape(everything), shape(harmony), shape(low) * weight])


def key_probabilities(features: np.ndarray) -> np.ndarray:
    """Probability of the 24 keys: C major … B major, C minor … B minor."""
    major, minor, bias = _profiles()
    turned = np.stack([np.roll(features, -pc, axis=1) for pc in range(12)])
    z = np.r_[(turned * major).sum((1, 2)), (turned * minor).sum((1, 2)) + bias]
    p = np.exp(z - z.max())
    return p / p.sum()


def estimate_key(bass: np.ndarray, other: np.ndarray, vocals: np.ndarray, sr: int) -> KeyReport:
    p = key_probabilities(key_features(bass, other, vocals, sr))
    names = [key_name(i % 12, "minor" if i >= 12 else "major") for i in range(24)]
    order = np.argsort(p)[::-1]
    best = int(order[0])
    return KeyReport(
        key=Measured(value=names[best], confidence=round(float(p[best]), 3)),
        camelot=camelot(best % 12, "minor" if best >= 12 else "major"),
        alternatives=[names[i] for i in order[1:3] if p[i] >= 0.05],
    )


@register
class KeyAnalyzer(Analyzer):
    name = "key"
    version = "0.3.2"
    requires = ("separation",)

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> KeyReport:
        stems: Stems = inputs["separation"]
        if stems.is_drum_only_input:
            raise AnalyzerSkipped("the input is drums only", "la entrada es solo batería")
        silence = np.zeros(ctx.audio.n_samples, dtype=np.float32)
        bass, other, vocals = (
            a.mono() if (a := stems.get(n)) is not None else silence
            for n in ("bass", "other", "vocals")
        )
        return estimate_key(bass, other, vocals, ctx.audio.sr)


class LoudnessReport(BaseModel):
    integrated_lufs: Measured[float]
    true_peak_dbtp: float
    lra_lu: float
    plr_db: float
    crest_db: float


def measure_loudness(samples: np.ndarray, sr: int) -> LoudnessReport:
    import pyloudnorm

    data = samples.T.astype(np.float64)
    meter = pyloudnorm.Meter(sr)
    lufs = float(meter.integrated_loudness(data))
    if not np.isfinite(lufs):
        raise AnalyzerSkipped(
            "the audio is silent (or nearly)", "el audio está en silencio (o casi)"
        )
    up = resample_poly(samples, 4, 1, axis=1)
    tp = 20 * np.log10(np.max(np.abs(up)) + 1e-12)
    # Short-term loudness (3 s windows, 1 s hop), gated at -20 LU like EBU R128 LRA.
    win, hop = 3 * sr, sr
    st = []
    for start in range(0, max(1, data.shape[0] - win + 1), hop):
        seg = data[start : start + win]
        if len(seg) == win:
            v = meter.integrated_loudness(seg)
            if np.isfinite(v):
                st.append(v)
    st_arr = np.array([v for v in st if v > lufs - 20])
    lra = float(np.percentile(st_arr, 95) - np.percentile(st_arr, 10)) if len(st_arr) > 2 else 0.0
    rms = 20 * np.log10(np.sqrt(np.mean(samples**2)) + 1e-12)
    peak = 20 * np.log10(np.max(np.abs(samples)) + 1e-12)
    return LoudnessReport(
        integrated_lufs=Measured(value=round(lufs, 2), confidence=1.0, unit="LUFS"),
        true_peak_dbtp=round(float(tp), 2),
        lra_lu=round(lra, 2),
        plr_db=round(float(tp - lufs), 2),
        crest_db=round(float(peak - rms), 2),
    )


class LoudnessConfig(AnalyzerConfig):
    pass


@register
class LoudnessAnalyzer(Analyzer):
    name = "loudness"
    version = "0.1.1"
    config_model = LoudnessConfig

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> LoudnessReport:
        if ctx.audio.duration < 3.5:
            raise AnalyzerSkipped(
                "audio too short to measure loudness", "audio demasiado corto para medir loudness"
            )
        return measure_loudness(ctx.audio.samples, ctx.audio.sr)
