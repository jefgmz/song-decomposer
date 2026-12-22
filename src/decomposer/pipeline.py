"""Composition root: builds the analyzer graph and turns a run into a SongReport + artifacts."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import decomposer.analyzers  # noqa: F401  (registers analyzers)
from decomposer import i18n
from decomposer.analyzers.arrangement import ArrangementMap
from decomposer.analyzers.bassline import BassLine
from decomposer.analyzers.beats import NeuralBeats
from decomposer.analyzers.beats import available as beats_available
from decomposer.analyzers.drums import DrumHits, DrumOnsetConfig, DrumOnsets
from decomposer.analyzers.grid import Grid, GridAnalyzer
from decomposer.analyzers.groove import GrooveDNA, GrooveReport
from decomposer.analyzers.patterns import PatternMatcher
from decomposer.analyzers.pocket import PocketMeter
from decomposer.analyzers.roles import RoleMap
from decomposer.analyzers.separation import (
    Separation,
    SeparationConfig,
    Stems,
    demucs_available,
)
from decomposer.analyzers.sound import SoundDNA
from decomposer.analyzers.tonal import (
    KeyAnalyzer,
    KeyReport,
    LoudnessAnalyzer,
    with_bass_support,
)
from decomposer.analyzers.voices import DrumVoices
from decomposer.audio import Audio, load_audio
from decomposer.core.cache import DiskCache, NullCache
from decomposer.core.graph import Pipeline, RunResult
from decomposer.exporters.bass_midi import bass_tick_map, write_bass_midi
from decomposer.exporters.media import export_media
from decomposer.exporters.midi import write_drums_midi, write_groove_template_midi
from decomposer.exporters.report import (
    Alignment,
    SongReport,
    SourceInfo,
    VoiceGroupReport,
    render_markdown,
)

Separator = Literal["auto", "passthrough", "hpss", "demucs"]
DEFAULT_TARGETS = (
    "loudness",
    "key",
    "grid",
    "groove",
    "patterns",
    "pocket",
    "arrangement",
    "roles",
    "sound",
    "bassline",
)


def build_pipeline(
    separator: Separator = "auto",
    drum_method: Literal["nmf", "bands"] = "nmf",
    use_cache: bool = True,
    cache_dir: Path | None = None,
) -> Pipeline:
    if separator == "auto":
        # Resolved here so the cache key names the backend that ran: after installing Demucs, a
        # re-analysis must not find the old HPSS stems under "auto".
        separator = "demucs" if demucs_available() else "hpss"
    analyzers = [
        Separation(SeparationConfig(backend=separator)),
        DrumOnsets(DrumOnsetConfig(method=drum_method)),
        *([NeuralBeats()] if beats_available() else []),
        GridAnalyzer(),
        DrumVoices(),
        GrooveDNA(),
        PatternMatcher(),
        PocketMeter(),
        ArrangementMap(),
        RoleMap(),
        SoundDNA(),
        BassLine(),
        KeyAnalyzer(),
        LoudnessAnalyzer(),
    ]
    return Pipeline(analyzers, DiskCache(cache_dir) if use_cache else NullCache())


def build_report(result: RunResult, source: SourceInfo) -> SongReport:
    o = result.outputs
    stems: Stems | None = o.get("separation")
    # The report speaks of the voiced hits (snare split from percussion), not the raw detection.
    hits: DrumHits | None = o.get("voices") or o.get("drums")
    grid: Grid | None = o.get("grid")
    notes = [str(n) for n in hits.notes] if hits else []  # core.graph.Text: read in this language
    if stems is not None and stems.backend == "hpss":
        notes.append(
            i18n.t(
                "DSP separation (HPSS): install the `separation` extra (Demucs) for cleaner stems "
                "and more confidence on dense mixes.",
                "Separación DSP (HPSS): instala el extra `separation` (Demucs) para stems más limpios "
                "y mayor confianza en mezclas densas.",
            )
        )
    notes.append(
        i18n.t(
            "Bars of 4/4 and 3/4 are recognised. Drums in 3 classes (kick, snare/clap/rim, "
            "hats/cymbals).",
            "Se reconocen compases de 4/4 y 3/4. Batería en 3 clases (kick, snare/clap/rim, "
            "hats/platillos).",
        )
    )
    return SongReport(
        source=source,
        separation=stems.backend if stems else None,
        drum_method=hits.method if hits else None,
        analyzers=result.versions,
        tempo=grid.to_report() if grid else None,
        key=_key_with_bass(o.get("key"), o.get("bassline")),
        loudness=o.get("loudness"),
        groove=o.get("groove"),
        patterns=o.get("patterns"),
        pocket=o.get("pocket"),
        arrangement=o.get("arrangement"),
        roles=o.get("roles"),
        sound=o.get("sound"),
        bassline=o.get("bassline"),
        voices=_voice_groups(hits),
        skipped=result.skipped,
        notes=notes,
    )


def _key_with_bass(key: KeyReport | None, bass) -> KeyReport | None:
    if key is None or bass is None:
        return key
    bk = getattr(bass, "bass_key", None)
    return with_bass_support(key, bass.key_support, bk.confidence if bk is not None else None)


def _voice_groups(hits: DrumHits | None) -> list[VoiceGroupReport]:
    split = getattr(hits, "voice_split", None)
    if split is None:
        return []
    return [VoiceGroupReport(**vars(g)) for g in split.groups]


@dataclass
class AnalysisOutput:
    report: SongReport
    out_dir: Path
    result: RunResult


def analyze_audio(
    audio: Audio,
    name: str,
    out_dir: Path,
    separator: Separator = "auto",
    use_cache: bool = True,
    on_progress: Callable[[str, int, int], None] | None = None,
    media: bool = False,
    cache_dir: Path | None = None,
    langs: Sequence[str] | None = None,
) -> AnalysisOutput:
    """Run the full analysis and write every artifact to out_dir.

    media: also write stems/*.mp3 and peaks.json for the UI and the DAW bundle (docs/api.md).
    langs: the languages to write the report in (report.json is English, report.es.json Spanish). Default: the
    current one. The others re-run only the analyzers that write text; the rest come from the cache.
    """
    pipeline = build_pipeline(separator, use_cache=use_cache, cache_dir=cache_dir)
    result = pipeline.run(audio, DEFAULT_TARGETS, on_progress=on_progress)
    source = SourceInfo(
        file=name,
        duration_s=round(audio.duration, 3),
        sample_rate=audio.sr,
        fingerprint=audio.fingerprint()[:16],
    )
    report = build_report(result, source)

    out_dir.mkdir(parents=True, exist_ok=True)
    hits: DrumHits | None = result.outputs.get("voices") or result.outputs.get("drums")
    grid: Grid | None = result.outputs.get("grid")
    groove: GrooveReport | None = result.outputs.get("groove")
    if hits is not None and grid is not None:
        tm = write_drums_midi(hits, grid, out_dir / "drums.mid")
        sub = groove.template.steps_per_beat if groove else 4
        write_drums_midi(hits, grid, out_dir / "drums_quantized.mid", quantize_to=sub)
        report.alignment = Alignment(bar_one_audio_s=round(tm.seconds_at_bar_one(), 4))
        report.artifacts["drums_midi"] = "drums.mid"
        report.artifacts["drums_quantized_midi"] = "drums_quantized.mid"
    bass = result.outputs.get("bassline")
    if bass is not None and grid is not None and bass.note_events:
        # Same tick map as the drums, so both MIDI files line up bar for bar in the DAW.
        btm = tm if hits is not None else bass_tick_map(grid, bass.note_events)
        write_bass_midi(bass.note_events, btm, out_dir / "bass.mid", grid=grid)
        report.artifacts["bass_midi"] = "bass.mid"
    if groove is not None:
        write_groove_template_midi(groove.template, out_dir / "groove_template.mid")
        (out_dir / "groove.json").write_text(groove.template.model_dump_json(indent=2))
        report.artifacts["groove_template_midi"] = "groove_template.mid"
        report.artifacts["groove_json"] = "groove.json"

    if media:
        if on_progress is not None:
            on_progress("media", 1, 1)
        report.artifacts.update(export_media(audio, result.outputs.get("separation"), out_dir))

    _write_report(report, out_dir)
    for lang in langs or ():
        if i18n.parse(lang) == i18n.current():
            continue
        with i18n.use(lang):
            other = build_report(pipeline.run(audio, DEFAULT_TARGETS), source)
            other.alignment, other.artifacts = report.alignment, dict(report.artifacts)
            _write_report(other, out_dir)
    return AnalysisOutput(report, out_dir, result)


def _write_report(report: SongReport, out_dir: Path) -> None:
    lang = i18n.current()
    (out_dir / i18n.report_name(lang)).write_text(report.model_dump_json(indent=2))
    (out_dir / i18n.report_name(lang, "md")).write_text(render_markdown(report))


def analyze_file(
    path: Path, out_dir: Path | None = None, separator: Separator = "auto", use_cache: bool = True
) -> AnalysisOutput:
    audio = load_audio(path)
    out = out_dir or Path("out") / path.stem
    return analyze_audio(audio, path.name, out, separator, use_cache)


def load_groove(path: Path):
    from decomposer.analyzers.groove import GrooveTemplate

    return GrooveTemplate.model_validate(json.loads(path.read_text()))
