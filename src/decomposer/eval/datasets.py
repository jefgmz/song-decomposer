"""More music with known answers, read the same way as GTZAN (eval/gtzan.py).

- Ballroom: 698 excerpts of 30 s of ten dances (cha-cha, samba, rumba, jive, tango, waltz...), with beats and
  bars (Krebs, Böck and Widmer 2013, via CPJKU/beat_this_annotations, MIT). Latin rhythms and 3/4.
- GiantSteps+ Key: 600 Beatport previews of 2 min of electronic music, keys by experts (Faraldo et al., CC
  BY-SA 4.0); the Beatport genre and BPM come with each one.
- BabySlakh: 20 multitrack songs rendered from MIDI (Manilow et al., CC BY 4.0): the exact notes of the bass.

Audio is research data: it stays in ~/.cache/song-decomposer/datasets and is never redistributed.
"""

from __future__ import annotations

import json
import re
import tarfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from decomposer.core.cache import default_cache_dir
from decomposer.i18n import t

# Where each archive comes from, and what it must be. Checked before anything is unpacked.
SOURCES: dict[str, tuple[str, str, int, str]] = {
    # name: (url, file, bytes, "algorithm:digest")
    "gtzan": (
        "https://huggingface.co/datasets/marsyas/gtzan/resolve/main/data/genres.tar.gz",
        "genres.tar.gz",
        1_226_192_050,
        "sha256:b28cc067ff6199bd826f5d1a6931458586d64acae7f44b2e882b7a97af057531",
    ),
    "giantsteps": (
        "https://zenodo.org/api/records/1095691/files/audio.zip/content",
        "audio.zip",
        855_761_126,
        "md5:8ec9ade888d5a88ce435d7fda031929b",
    ),
    "ballroom": (
        "https://mtg.upf.edu/ismir2004/contest/tempoContest/data1.tar.gz",
        "data1.tar.gz",
        1_453_888_083,
        "",
    ),
    "babyslakh": (
        "https://zenodo.org/api/records/4603870/files/babyslakh_16k.tar.gz/content",
        "babyslakh_16k.tar.gz",
        882_818_115,
        "md5:311096dc2bde7d61c97e930edbfc7f78",
    ),
}


def fetch(name: str) -> Path:
    """Download one archive, check its size and digest, and leave it in its folder. Ask first: they are big."""
    import hashlib
    import urllib.request

    url, file, size, digest = SOURCES[name]
    folder = root(name)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file
    if not target.exists():
        part = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:  # noqa: S310 (fixed https URL)
            while chunk := r.read(1 << 20):
                f.write(chunk)
        part.replace(target)
    if target.stat().st_size != size:
        raise ValueError(
            t("{f}: {n} bytes, expected {size}", "{f}: {n} bytes, se esperaban {size}",
              f=file, n=target.stat().st_size, size=size)
        )  # fmt: skip
    if digest:
        algo, want = digest.split(":")
        with target.open("rb") as f:
            got = hashlib.file_digest(f, algo).hexdigest()
        if got != want:
            raise ValueError(
                t("{f}: the checksum does not match", "{f}: la huella no coincide", f=file)
            )
    return target


def root(name: str) -> Path:
    return default_cache_dir() / "datasets" / name


def _split(name: str) -> str:
    """Stable halves by name: one to design on, one only to report."""
    return "dev" if zlib.crc32(name.encode()) % 2 == 0 else "test"


def _safe_extract(archive: Path, dest: Path, keep: tuple[str, ...]) -> None:
    """Only files with these suffixes, by their own names, inside dest."""
    dest = dest.resolve()
    opened = zipfile.ZipFile(archive) if archive.suffix == ".zip" else tarfile.open(archive)
    with opened as box:
        members = box.namelist() if isinstance(box, zipfile.ZipFile) else box.getnames()
        for name in members:
            target = (dest / name).resolve()
            if (
                not name.lower().endswith(keep)
                or "__MACOSX" in name
                or not target.is_relative_to(dest)
            ):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(box, zipfile.ZipFile):
                target.write_bytes(box.read(name))
            else:
                member = box.extractfile(name)
                if member is not None:
                    target.write_bytes(member.read())


# ---------------------------------------------------------------- Ballroom


@dataclass(frozen=True)
class BallroomClip:
    id: str
    genre: str  # the dance
    audio: Path

    @property
    def split(self) -> str:
        return _split(self.id)

    @property
    def stems_dir(self) -> Path:
        return root("ballroom") / "stems" / self.id

    def beats(self) -> np.ndarray:
        ann = (
            root("gtzan")
            / "ann"
            / "beat_this_annotations-main"
            / "ballroom"
            / "annotations"
            / "beats"
        )
        f = ann / f"ballroom_{self.id}.beats"
        if not f.exists():
            return np.zeros((0, 2))
        rows = [line.split() for line in f.read_text().splitlines() if line.strip()]
        return np.array([[float(r[0]), float(r[1]) if len(r) > 1 else 0.0] for r in rows])

    def key(self) -> str | None:
        return None


def ballroom() -> list[BallroomClip]:
    base = root("ballroom")
    if not (base / "audio").exists():
        _safe_extract(base / "data1.tar.gz", base / "audio", (".wav",))
    out = []
    for wav in sorted((base / "audio").rglob("*.wav")):
        if wav.name.startswith("."):
            continue
        out.append(BallroomClip(wav.stem, wav.parent.name, wav))
    return out


# ---------------------------------------------------------------- GiantSteps+ Key

# The expert labels mix modes and doubts: "Bb minor dorian", "E major | E minor", "Ab other".
_NOTE = {
    "Db": "C#",
    "Eb": "D#",
    "Gb": "F#",
    "Ab": "G#",
    "Bb": "A#",
    "F#": "F#",
    "D_": "C#",
    "B_": "A#",
    "E_": "D#",
}
_MINORISH = ("minor", "aeolian", "dorian", "phrygian", "harmonic", "melodic")


def parse_expert_key(text: str) -> str | None:
    """'G# minor', or None for 'other', several keys or anything unclear."""
    text = text.strip()
    if "|" in text or "other" in text or not text:
        return None
    m = re.match(r"^([A-G][b#_^]?)\s+(\w+)", text)
    if not m:
        return None
    note = _NOTE.get(m.group(1), m.group(1)).rstrip("^")
    mode = m.group(2)
    if mode in ("major", "ionian", "mixolydian", "lydian"):
        return f"{note} major"
    if mode.startswith(_MINORISH):
        return f"{note} minor"
    return None


@dataclass(frozen=True)
class EdmClip:
    id: str
    genre: str  # Beatport genre
    audio: Path
    label: str  # the expert's text
    beatport_bpm: float | None
    seconds: float = (
        30.0  # of the 2-minute preview that are separated and analysed (the first 90 got 60)
    )

    @property
    def split(self) -> str:
        return _split(self.id)

    @property
    def stems_dir(self) -> Path:
        return root("giantsteps") / "stems" / self.id

    def key(self) -> str | None:
        return parse_expert_key(self.label)

    def beats(self) -> np.ndarray:
        return np.zeros((0, 2))  # no beats annotated: tempo is judged on beatport_bpm


def giantsteps() -> list[EdmClip]:
    base = root("giantsteps")
    if not (base / "audio").exists():
        _safe_extract(base / "audio.zip", base / "audio", (".mp3", ".wav"))
    audio = {
        p.stem.split(".")[0].split(" ")[0]: p
        for p in (base / "audio").rglob("*")
        if p.suffix in (".mp3", ".wav")
    }
    out = []
    for f in sorted((base / "keys_gs+").glob("*.txt")):
        tid = f.name.split(" ")[0]
        meta_file = next((base / "meta").glob(f"{tid} *.json"), None)
        try:
            meta = json.loads(meta_file.read_text()) if meta_file else {}
        except ValueError:  # a few files are not valid JSON
            meta = {}
        genres = meta.get("genres") or [{}]
        if tid in audio:
            out.append(
                EdmClip(tid, genres[0].get("name", "?"), audio[tid], f.read_text(), meta.get("bpm"))
            )
    return out


# ---------------------------------------------------------------- BabySlakh


@dataclass(frozen=True)
class SlakhSong:
    id: str
    folder: Path
    bass: list[str]  # stem names (S01...) of the bass instruments

    @property
    def audio(self) -> Path:
        return self.folder / "mix.wav"

    @property
    def split(self) -> str:
        return "dev" if int(self.id[-5:]) % 2 else "test"

    @property
    def stems_dir(self) -> Path:
        return root("babyslakh") / "stems" / self.id

    def bass_notes(self) -> list[tuple[float, float, int]]:
        """(start s, end s, MIDI pitch) of every bass note, from the MIDI the audio was rendered from."""
        import mido

        out = []
        for stem in self.bass:
            f = self.folder / "MIDI" / f"{stem}.mid"
            mid = mido.MidiFile(str(f))
            t, sounding = 0.0, {}
            for msg in mid:
                t += msg.time
                if msg.type == "note_on" and msg.velocity > 0:
                    sounding[msg.note] = t
                elif msg.type in ("note_off", "note_on") and msg.note in sounding:
                    out.append((sounding.pop(msg.note), t, msg.note))
        return sorted(out)


def babyslakh() -> list[SlakhSong]:
    import yaml

    base = root("babyslakh")
    if not (base / "babyslakh_16k").exists():
        _safe_extract(base / "babyslakh_16k.tar.gz", base, (".wav", ".mid", ".yaml"))
    out = []
    for meta in sorted((base / "babyslakh_16k").glob("Track*/metadata.yaml")):
        info = yaml.safe_load(meta.read_text())
        bass = [
            name
            for name, s in (info.get("stems") or {}).items()
            if s.get("inst_class") == "Bass"
            and (
                meta.parent / "MIDI" / f"{name}.mid"
            ).exists()  # the flags in the file are unreliable
        ]
        if bass:
            out.append(SlakhSong(meta.parent.name, meta.parent, bass))
    return out
