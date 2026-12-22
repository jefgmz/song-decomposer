"""Listening material for the UI and the DAW bundle: stems as MP3 and waveform peaks (docs/api.md).

MP3 at ~192 kbps keeps a 6-minute track's four stems + mix around 40 MB instead of ~300 MB of WAV.
Peaks are the absolute maximum every 10 ms, so the UI draws waveforms without decoding audio.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from decomposer.analyzers.separation import Stems
from decomposer.audio import Audio

PEAKS_PER_S = 100
MP3_SR = 44100
STEM_ORDER = ("drums", "bass", "vocals", "other")
# Constant bitrate, 192 kbps (libsndfile's knob: 0 = 320 kbps .. 1 = 32). With a variable one browsers guess
# where a second is in the file: after a jump the stems played up to 295 ms off, each by its own amount.
MP3_COMPRESSION = 0.4


def write_mp3(path: Path, audio: Audio, gain: float = 1.0) -> None:
    a = audio if audio.sr == MP3_SR else audio.resampled(MP3_SR)
    x = a.samples.T
    x = x * gain
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(
        str(path),
        x,
        MP3_SR,
        format="MP3",
        subtype="MPEG_LAYER_III",
        compression_level=MP3_COMPRESSION,
        bitrate_mode="CONSTANT",
    )


def peaks(x: np.ndarray, sr: int, per_s: int = PEAKS_PER_S) -> list[float]:
    hop = max(1, sr // per_s)
    n = len(x) // hop
    if n == 0:
        return []
    p = np.abs(x[: n * hop]).reshape(n, hop).max(axis=1)
    return [round(float(v), 3) for v in p]


def export_media(audio: Audio, stems: Stems | None, out_dir: Path) -> dict[str, str]:
    """Write stems/*.mp3, stems/mix.mp3 and peaks.json. Returns artifact name → relative path."""
    artifacts: dict[str, str] = {}
    mono = {"mix": audio.mono()}
    parts = {}
    if stems is not None and stems.backend.startswith("demucs"):
        parts = {n: st for n in STEM_ORDER if (st := stems.get(n)) is not None}
    # Stems can exceed full scale after separation. One gain for all of them, so they still add up to
    # the mix at unity faders.
    top = max([float(np.max(np.abs(a.samples), initial=0.0)) for a in (audio, *parts.values())])
    gain = 1.0 / top if top > 1.0 else 1.0
    write_mp3(out_dir / "stems" / "mix.mp3", audio, gain)
    artifacts["stem_mix"] = "stems/mix.mp3"
    # Only real separations: HPSS "stems" are not something a producer would want to download.
    for name, st in parts.items():
        write_mp3(out_dir / "stems" / f"{name}.mp3", st, gain)
        artifacts[f"stem_{name}"] = f"stems/{name}.mp3"
        mono[name] = st.resampled(audio.sr).mono() if st.sr != audio.sr else st.mono()
    full = max(float(np.max(np.abs(mono["mix"]))), 1e-9)
    data = {
        "sr_peaks": PEAKS_PER_S,
        "duration_s": round(audio.duration, 3),
        # One scale for all lanes (the mix's peak), so a quiet stem looks quiet.
        "stems": {k: peaks(np.clip(v / full, -1, 1), audio.sr) for k, v in mono.items()},
    }
    (out_dir / "peaks.json").write_text(json.dumps(data, separators=(",", ":")))
    artifacts["peaks"] = "peaks.json"
    return artifacts
