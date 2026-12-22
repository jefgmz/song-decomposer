"""GTZAN: 1,000 real 30 s excerpts of ten genres, with beats, metre and key annotated by people.

The only suite here with real records from outside our own songs, so it says how the analysis generalises and
what its confidences are worth. Audio: Tzanetakis and Cook (2002), research use, never redistributed.
Beats: Marchand and Peeters, as curated in CPJKU/beat_this_annotations (MIT). Beat This! was not trained on
GTZAN: its authors keep it as the test set. Keys: Alexander Lerch and students.

Clips are split by number: DEV to design on, TEST only to report.
"""

from __future__ import annotations

import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from decomposer.core.cache import default_cache_dir

GENRES = (
    "blues", "classical", "country", "disco", "hiphop", "jazz", "metal", "pop", "reggae", "rock",
)  # fmt: skip
# jazz.00054 is a broken file in every copy of the dataset.
BROKEN = {"jazz.00054"}
_LERCH = ("A", "A#", "B", "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#")


def gtzan_dir() -> Path:
    return default_cache_dir() / "datasets" / "gtzan"


@dataclass(frozen=True)
class Clip:
    id: str  # "reggae.00012"
    genre: str
    number: int

    @property
    def split(self) -> str:
        return "dev" if self.number % 2 == 0 else "test"

    @property
    def audio(self) -> Path:
        return gtzan_dir() / "genres" / self.genre / f"{self.id}.wav"

    @property
    def stems_dir(self) -> Path:
        return gtzan_dir() / "stems" / self.id

    def beats(self) -> np.ndarray:
        """(time, position in the bar) rows; position 0 when unknown."""
        root = (
            gtzan_dir() / "ann" / "beat_this_annotations-main" / "gtzan" / "annotations" / "beats"
        )
        f = root / f"gtzan_{self.genre}_{self.number:05d}.beats"
        if not f.exists():
            return np.zeros((0, 2))
        rows = [line.split() for line in f.read_text().splitlines() if line.strip()]
        return np.array([[float(r[0]), float(r[1]) if len(r) > 1 else 0.0] for r in rows])

    def key(self) -> str | None:
        """ "G# minor", or None when it modulates or nobody could say."""
        root = gtzan_dir() / "ann" / "dataset-gtzan-key-master" / "gtzan_key" / "genres"
        f = root / self.genre / f"{self.id}.lerch.txt"
        if not f.exists():
            return None
        n = int(f.read_text().split()[0])
        return None if n < 0 else f"{_LERCH[n % 12]} {'major' if n < 12 else 'minor'}"


def clips(per_genre: int | None = None, split: str | None = None) -> list[Clip]:
    """The same clips every time; a smaller per_genre is a subset of a larger one."""
    order = np.random.default_rng(0).permutation(100)
    out: list[Clip] = []
    for g in GENRES:
        chosen = [Clip(f"{g}.{n:05d}", g, int(n)) for n in order]
        chosen = [c for c in chosen if c.id not in BROKEN and split in (None, c.split)]
        out += chosen[:per_genre]
    return out


def extract(archive: Path) -> None:
    """Only the .wav files, by their own names."""
    with tarfile.open(archive) as tar:
        for m in tar:
            name = Path(m.name)
            if m.isfile() and name.suffix == ".wav" and name.parent.name in GENRES:
                dest = gtzan_dir() / "genres" / name.parent.name / name.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                src = tar.extractfile(m)
                if src is not None and not name.name.startswith("."):
                    dest.write_bytes(src.read())


# ---------------------------------------------------------------- truths and scores


def true_bpm(beats: np.ndarray) -> float | None:
    return 60.0 / float(np.median(np.diff(beats[:, 0]))) if len(beats) >= 8 else None


def true_metre(beats: np.ndarray) -> int | None:
    """Beats per bar, when the whole clip keeps it."""
    ones = np.nonzero(beats[:, 1] == 1)[0] if len(beats) else []
    sizes = np.diff(ones)
    if len(sizes) < 3 or np.mean(sizes == np.median(sizes)) < 0.9:
        return None
    return int(np.median(sizes))


def tempo_level(est: float, ref: float, tol: float = 0.04) -> str:
    """'exact', 'octave' (x2, /2, x3, /3: another valid way to count) or 'wrong'."""
    if abs(est / ref - 1) <= tol:
        return "exact"
    if any(abs(est / (ref * f) - 1) <= tol for f in (2, 0.5, 3, 1 / 3)):
        return "octave"
    return "wrong"


def beat_f1(est: np.ndarray, ref: np.ndarray, window: float = 0.07) -> float:
    from decomposer.eval.metrics import match_onsets

    if len(est) == 0 or len(ref) == 0:
        return 0.0
    return 2 * len(match_onsets(np.sort(est), ref, window)) / (len(est) + len(ref))


_PCS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def key_relation(est: str, ref: str) -> str:
    """MIREX categories: exact, fifth, relative, parallel, other."""
    (te, me), (tr, mr) = est.split(), ref.split()
    d = (_PCS.index(te) - _PCS.index(tr)) % 12
    if me == mr:
        return "exact" if d == 0 else "fifth" if d in (5, 7) else "other"
    if d == 0:
        return "parallel"
    return "relative" if d == (9 if mr == "major" else 3) else "other"


MIREX_WEIGHT = {"exact": 1.0, "fifth": 0.5, "relative": 0.3, "parallel": 0.2, "other": 0.0}


def stems_of(clip):  # any clip with .audio and .stems_dir (eval/datasets.py)
    """The four Demucs stems, separated once and kept as FLAC (~2 MB per clip)."""
    import soundfile as sf

    from decomposer.analyzers.separation import Stems, _demucs
    from decomposer.audio import Audio, load_audio

    folder = clip.stems_dir
    names = ("drums", "bass", "other", "vocals")
    if not (folder / "vocals.flac").exists():
        audio = load_audio(clip.audio)
        limit = getattr(clip, "seconds", None)  # long previews: a minute says the key just as well
        if limit and audio.duration > limit:
            audio = Audio(audio.samples[:, : int(limit * audio.sr)], audio.sr)
        stems = _demucs(audio, "htdemucs", "auto")
        folder.mkdir(parents=True, exist_ok=True)
        for n in names:  # vocals last: its presence means the four are complete
            half = stems.stems[n].resampled(22050)
            sf.write(folder / f"{n}.flac", np.clip(half.mono(), -1, 1), 22050, subtype="PCM_16")
    out = {}
    for n in names:
        x, sr = sf.read(folder / f"{n}.flac", dtype="float32")
        out[n] = Audio.from_mono(x, sr).resampled(44100)
    return Stems(out, "demucs:htdemucs", 0.85)


def separate_all(todo: list[Clip]) -> Iterator[Clip]:
    for c in todo:
        stems_of(c)
        yield c


# ---------------------------------------------------------------- the suite


def _evaluate(clip: Clip) -> dict:
    """Every claim that can be checked on this clip: {claim: (right, confidence)}, plus details."""
    import torch

    from decomposer import pipeline as p
    from decomposer.audio import load_audio
    from decomposer.core.graph import Analyzer, Pipeline

    torch.set_num_threads(1)  # one clip per process
    stems = stems_of(clip)

    class Given(Analyzer):
        name = "separation"
        version = "given"

        def run(self, ctx, inputs):
            return stems

    rest = [a for a in p.build_pipeline("demucs", use_cache=False).analyzers.values()]
    pipe = Pipeline([Given(), *(a for a in rest if a.name != "separation")])
    out = pipe.run(load_audio(clip.audio), ("grid", "key", "bassline", "patterns")).outputs
    beats, grid = clip.beats(), out.get("grid")
    row: dict = {"id": clip.id, "genre": clip.genre, "claims": {}}
    bpm = (
        true_bpm(beats) or getattr(clip, "beatport_bpm", None) or None
    )  # a store BPM of 0 is unknown
    if bpm is not None and len(beats) == 0 and grid:  # a store's BPM: tempo only
        level = tempo_level(grid.bpm, bpm)
        row["tempo_level"] = level
        row["claims"]["tempo.bpm"] = (level == "exact", grid.tempo_confidence)
    elif bpm is not None:
        level = tempo_level(grid.bpm, bpm) if grid else "wrong"
        row["tempo_level"] = level
        row["claims"]["tempo.bpm"] = (level == "exact", grid.tempo_confidence if grid else 0.0)
        end = float(beats[-1, 0]) + 0.1
        mine = grid.beats[(grid.beats > -0.05) & (grid.beats < end)] if grid else np.zeros(0)
        row["beat_f1"] = beat_f1(mine, beats[:, 0])
        ones = beats[beats[:, 1] == 1, 0]
        if len(ones) > 2 and grid:
            first = grid.beats[grid.downbeat_index % grid.beats_per_bar :: grid.beats_per_bar]
            row["downbeat_f1"] = beat_f1(first[(first > -0.05) & (first < end)], ones)
            row["claims"]["tempo.downbeat"] = (
                row["downbeat_f1"] > 0.8,
                grid.downbeat_confidence,
            )
        metre = true_metre(beats)
        if metre is not None and grid:
            row["claims"]["tempo.metre"] = (grid.beats_per_bar == metre, grid.metre_confidence)
    truth = clip.key()
    if truth is not None:
        key = p._key_with_bass(out.get("key"), out.get("bassline"))
        row["key_relation"] = key_relation(key.key.value, truth) if key else "other"
        row["claims"]["key"] = (
            row["key_relation"] == "exact",
            key.key.confidence if key else 0.0,
        )
    patterns = out.get("patterns")
    row["pattern"] = patterns.best.value if patterns and patterns.best else None
    return row


def evaluate_gtzan(
    per_genre: int | None = None, split: str = "test", jobs: int = 4, which: list | None = None
) -> list[dict]:
    """Only clips already separated (`stems_of`); separating 100 takes ~8 minutes on an M1."""
    from concurrent.futures import ProcessPoolExecutor

    ready = [
        c
        for c in (which if which is not None else clips(per_genre, split))
        if (c.stems_dir / "vocals.flac").exists()
    ]
    with ProcessPoolExecutor(jobs) as pool:
        return list(pool.map(_evaluate, ready, chunksize=2))


BINS = (0.0, 0.5, 0.65, 0.8, 0.9, 1.01)


def reliability(pairs: list[tuple[bool, float]]) -> dict:
    """How often it was right, how often it said it would be, and both by level of confidence."""
    ok = np.array([p[0] for p in pairs], dtype=float)
    said = np.array([p[1] for p in pairs], dtype=float)
    levels = []
    for lo, hi in zip(BINS, BINS[1:], strict=False):
        sel = (said >= lo) & (said < hi)
        if sel.any():
            levels.append(
                {
                    "from": lo,
                    "to": min(1.0, hi),
                    "n": int(sel.sum()),
                    "right": round(ok[sel].mean(), 3),
                }
            )
    return {
        "n": len(pairs),
        "right": round(float(ok.mean()), 3),
        "said": round(float(said.mean()), 3),
        "levels": levels,
    }
