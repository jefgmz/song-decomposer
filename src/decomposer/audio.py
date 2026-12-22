"""Audio container and I/O. All analysis runs on float32 arrays shaped (channels, samples)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from decomposer.i18n import t

DEFAULT_SR = 44100


@dataclass(frozen=True, eq=False)
class Audio:
    samples: np.ndarray  # (channels, n), float32
    sr: int

    def __post_init__(self) -> None:
        if self.samples.ndim != 2:
            raise ValueError(f"Audio.samples must be 2-D (channels, n), got {self.samples.shape}")

    @classmethod
    def from_mono(cls, x: np.ndarray, sr: int) -> Audio:
        return cls(np.ascontiguousarray(x, dtype=np.float32)[None, :], sr)

    @property
    def channels(self) -> int:
        return self.samples.shape[0]

    @property
    def n_samples(self) -> int:
        return self.samples.shape[1]

    @property
    def duration(self) -> float:
        return self.n_samples / self.sr

    def mono(self) -> np.ndarray:
        return self.samples.mean(axis=0)

    def fingerprint(self) -> str:
        """Content hash: identical audio gets the same cache keys regardless of file name."""
        h = hashlib.sha256()
        h.update(str(self.sr).encode())
        h.update(np.ascontiguousarray(self.samples, dtype=np.float32).tobytes())
        return h.hexdigest()

    def resampled(self, sr: int) -> Audio:
        if sr == self.sr:
            return self
        g = gcd(sr, self.sr)
        y = resample_poly(self.samples, sr // g, self.sr // g, axis=1)
        return Audio(y.astype(np.float32), sr)


MIN_SR, MAX_SR = 8000, 192_000
MAX_CHANNELS = 2


class UnsupportedAudio(ValueError):
    """The file is not audio, or its format needs ffmpeg (m4a/aac) and ffmpeg is not installed."""


def max_seconds() -> float:
    return float(os.environ.get("DECOMPOSER_MAX_MINUTES", "20")) * 60


def _check_duration(seconds: float) -> None:
    """Decoded audio plus stems take ~2 GB of memory per 10 minutes: refuse DJ sets up front."""
    if seconds > max_seconds():
        raise UnsupportedAudio(
            t(
                "it lasts {m:.0f} min and the maximum is {top:.0f}",
                "dura {m:.0f} min y el máximo es {top:.0f}",
                m=seconds / 60,
                top=max_seconds() / 60,
            )
        )


def _check_header(info) -> None:
    """Before decoding: a file of a few bytes can announce a sample rate or channels that need gigabytes."""
    if not MIN_SR <= info.samplerate <= MAX_SR:
        raise UnsupportedAudio(
            t(
                "unsupported sample rate ({sr} Hz)",
                "frecuencia de muestreo no soportada ({sr} Hz)",
                sr=info.samplerate,
            )
        )
    if info.channels > MAX_CHANNELS:
        raise UnsupportedAudio(
            t(
                "it has {n} channels: use a mono or stereo file",
                "tiene {n} canales: usa un archivo mono o estéreo",
                n=info.channels,
            )
        )
    _check_duration(info.duration)


def _decode_aac(path: Path) -> np.ndarray:
    """m4a / aac through ffmpeg, which libsndfile cannot read.

    ffmpeg guesses formats from the content, and some (playlists, concat scripts) are instructions to open
    other files or addresses. So the content must be what the extension promised, the demuxer is fixed, and
    only the file itself may be read.
    """
    bad = UnsupportedAudio(t("could not read {name}", "no se pudo leer {name}", name=path.name))
    with path.open("rb") as f:
        head = f.read(12)
    if head[4:8] == b"ftyp":
        demuxer = "mov"
    elif len(head) > 1 and head[0] == 0xFF and head[1] & 0xF6 == 0xF0:
        demuxer = "aac"
    else:
        raise bad
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        return _decode_with_macos(path, bad)
    cmd = [
        ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-f", demuxer,
        "-i", f"file:{path.resolve()}", "-map", "0:a:0", "-t", str(max_seconds() + 1), "-ac", "2",
        "-ar", str(DEFAULT_SR), "-f", "f32le", "pipe:1",
    ]  # fmt: skip
    try:
        run = subprocess.run(cmd, capture_output=True, timeout=120, check=True)
    except (subprocess.SubprocessError, OSError) as e:
        raise bad from e
    return np.frombuffer(run.stdout, dtype="<f4").reshape(-1, 2).T.astype(np.float32)


def _decode_with_macos(path: Path, bad: UnsupportedAudio) -> np.ndarray:
    """The converter that comes with macOS, for Macs without ffmpeg."""
    tool = Path("/usr/bin/afconvert")
    if not tool.exists():
        raise UnsupportedAudio(
            t(
                "{name}: reading m4a needs ffmpeg",
                "{name}: para leer m4a hace falta ffmpeg",
                name=path.name,
            )
        )
    import resource  # not on Windows, where this never runs

    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "a.wav"
        cmd = [
            str(tool),
            "-f",
            "WAVE",
            "-d",
            f"LEF32@{DEFAULT_SR}",
            "-c",
            "2",
            str(path.resolve()),
            str(wav),
        ]
        try:
            # It has no option to stop early: the system cuts it when the output passes the longest song.
            room = int((max_seconds() + 5) * DEFAULT_SR * 2 * 4)
            subprocess.run(
                cmd, capture_output=True, timeout=120, check=True,
                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (room, room)),
            )  # fmt: skip
            _check_duration(sf.info(str(wav)).duration)
            data, _ = sf.read(str(wav), dtype="float32", always_2d=True)
        except (subprocess.SubprocessError, sf.LibsndfileError, OSError) as e:
            raise bad from e
    return np.ascontiguousarray(data.T)


def load_audio(path: str | Path, sr: int = DEFAULT_SR) -> Audio:
    try:
        _check_header(sf.info(str(path)))
        data, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
        samples = np.ascontiguousarray(data.T)
    except sf.LibsndfileError:
        samples, file_sr = _decode_aac(Path(path)), DEFAULT_SR
    _check_duration(samples.shape[1] / file_sr)
    if samples.shape[1] == 0:
        raise UnsupportedAudio(
            t("{name} has no audio", "{name} no tiene audio", name=Path(path).name)
        )
    return Audio(samples, int(file_sr)).resampled(sr)


def save_audio(path: str | Path, audio: Audio, subtype: str = "PCM_24") -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), audio.samples.T, audio.sr, subtype=subtype)
