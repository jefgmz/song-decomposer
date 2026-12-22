"""The DAW package: everything aligned to bar 1, ready to drag into Ableton Live or FL Studio.

MIDI bar 1 is the bar that contains the start of the audio (exporters.midi.song_bar_one), which may begin a
fraction of a second before it. The stems in the package are FLAC with exactly that much silence added in
front, so MIDI and audio dropped at bar 1 of a project at the song's tempo line up with no nudging. FLAC,
not MP3: MP3 encoders add ~26 ms of priming silence that some DAWs do not compensate.

The package is in the language of the request: its readme, the report and the names of the files inside.
"""

from __future__ import annotations

import logging
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from decomposer import i18n
from decomposer.api.jobs import read_report
from decomposer.exporters import ableton

log = logging.getLogger(__name__)

ROOT_FILES = ("drums.mid", "drums_quantized.mid", "bass.mid", "groove_template.mid", "groove.json")
STEMS = ("mix", "drums", "bass", "vocals", "other")
# ASCII file names: some unzip tools ignore the zip UTF-8 flag and mangle "batería". (English, Spanish)
STEM_NAMES: dict[str, tuple[str, str]] = {
    "mix": ("mix (original)", "mix (original)"),
    "drums": ("drums", "bateria"),
    "bass": ("bass", "bajo"),
    "vocals": ("vocals", "voces"),
    "other": ("synths and fx", "synths y fx"),
}


STEM_LABELS: dict[str, tuple[str, str]] = {
    "mix": ("Original mix", "Mix original"),
    "drums": ("Drums", "Batería"),
    "bass": ("Bass", "Bajo"),
    "vocals": ("Vocals", "Voces"),
    "other": ("Synths and FX", "Synths y FX"),
}


def stem_name(key: str) -> str:
    return i18n.pick(*STEM_NAMES[key])


def readme_name() -> str:
    return i18n.pick("README.txt", "LEEME.txt")


def report_md_name() -> str:
    return i18n.pick("analysis.md", "analisis.md")


def package_name(title: str) -> str:
    return i18n.t("{title} - DAW package.zip", "{title} - paquete DAW.zip", title=title)


def _report_md(out: Path) -> Path | None:
    """The Markdown report in the current language; analyses older than bilingual reports have report.md."""
    for name in (i18n.report_name(i18n.current(), "md"), "report.md"):
        if (out / name).exists():
            return out / name
    return None


def aligned_stem(src: Path, bar_one_s: float) -> tuple[np.ndarray, int]:
    """The stem shifted so that sample 0 is bar 1: silence in front, or trimmed if bar 1 is later."""
    x, sr = sf.read(str(src), dtype="float32", always_2d=True)
    shift = int(round(-bar_one_s * sr))
    if shift > 0:
        x = np.concatenate([np.zeros((shift, x.shape[1]), np.float32), x])
    elif shift < 0:
        x = x[-shift:]
    return x, sr


def build(out: Path, title: str, ableton_template: Path | None = None) -> Path:
    """Write the package to a temporary .zip and return its path (the caller deletes it)."""
    r = read_report(out, i18n.current()) or {}
    bar1 = float((r.get("alignment") or {}).get("bar_one_audio_s") or 0.0)
    tmp = tempfile.NamedTemporaryFile(prefix="daw-", suffix=".zip", delete=False)
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_STORED) as z:  # FLAC/MIDI do not compress
        for name in ROOT_FILES:
            f = out / name
            if f.exists():
                z.write(f, f"{title}/{name}")
        md = _report_md(out)
        if md is not None:
            z.write(md, f"{title}/{report_md_name()}")
        stems: list[ableton.AudioStem] = []
        for name in STEMS:
            src = out / "stems" / f"{name}.mp3"
            if not src.exists():
                continue
            x, sr = aligned_stem(src, bar1)
            with tempfile.NamedTemporaryFile(suffix=".flac") as fl:
                sf.write(fl.name, x, sr, format="FLAC", subtype="PCM_16")
                rel = f"stems/{stem_name(name)}.flac"
                z.write(fl.name, f"{title}/{rel}")
                size = Path(fl.name).stat().st_size
            label = i18n.pick(*STEM_LABELS[name])
            stems.append(
                ableton.AudioStem(
                    name, label, rel, len(x) / sr, len(x), sr, size, muted=name == "mix"
                )
            )
        als = live_set(out, r, bar1, stems, ableton_template)
        if als is not None:
            # The folder is itself a Live project, so the set finds stems/ wherever it is unzipped.
            z.writestr(f"{title}/{title}.als", als)
            z.writestr(f"{title}/Ableton Project Info/", b"")
        names = [stem_name(s.key) for s in stems]
        z.writestr(f"{title}/{readme_name()}", readme(r, bar1, names, title if als else None))
    return Path(tmp.name)


def live_set(
    out: Path, r: dict[str, Any], bar1: float, stems: list[ableton.AudioStem], template: Path | None
) -> bytes | None:
    """The Ableton project, or None: no template, or a tempo that breathes."""
    tempo = r.get("tempo") or {}
    bpm = (tempo.get("bpm") or {}).get("value")
    if template is None or not bpm or not (tempo.get("click_locked") or {}).get("value"):
        return None
    midi = [
        ableton.MidiPart(key, label, out / f)
        for key, label, f in (
            ("drums", i18n.t("Drums MIDI", "Batería MIDI"), "drums.mid"),
            ("bass", i18n.t("Bass MIDI", "Bajo MIDI"), "bass.mid"),
        )
        if (out / f).exists()
    ]
    sections = (r.get("arrangement") or {}).get("sections") or []
    locators = [(4.0 * s["start_bar"], s["name"]) for s in sections]
    try:
        # Stems alone: the full mix plays muted, to compare.
        return ableton.build_set(template, float(bpm), midi, stems, locators)
    except ableton.NoTemplate as e:
        log.warning("no .als in the package: %s", e)
        return None


def readme(r: dict[str, Any], bar1: float, stems: list[str], project: str | None = None) -> str:
    t = i18n.t
    tempo = r.get("tempo") or {}
    bpm = (tempo.get("bpm") or {}).get("value")
    constant = (tempo.get("click_locked") or {}).get("value")
    key = (r.get("key") or {}).get("key", {}).get("value")
    camelot = (r.get("key") or {}).get("camelot")
    title = t("Song Decomposer · package for the DAW", "Song Decomposer · paquete para el DAW")
    lines = [title, "=" * 38, ""]
    if bpm:
        lines.append(
            f"Tempo: {bpm:g} BPM"
            + (
                t(" (steady)", " (constante)")
                if constant
                else t(" (breathes: see below)", " (respira: ver abajo)")
            )
        )
    if key:
        lines.append(
            t("Key: {key}", "Tonalidad: {key}", key=key) + (f" ({camelot})" if camelot else "")
        )
    md = report_md_name()
    lines += [
        "",
        t("EVERYTHING STARTS AT BAR 1", "TODO EMPIEZA EN EL COMPÁS 1"),
        t("  Create a project at {bpm} BPM and drag the MIDI files and the stems to bar 1.",
          "  Crea un proyecto a {bpm} BPM y arrastra los MIDI y los stems al compás 1.", bpm=f"{bpm:g}")
        if bpm
        else t("  Drag the MIDI files and the stems to bar 1.", "  Arrastra los MIDI y los stems al compás 1."),
        t("  The stems carry {ms} ms of silence at the start to land on the grid.",
          "  Los stems traen {ms} ms de silencio al inicio para caer en el grid.", ms=f"{max(0.0, -bar1) * 1000:.0f}"),
        "",
        t("Files", "Archivos"),
        *([t("  {p}.als   Ableton Live project with everything in place",
             "  {p}.als   proyecto de Ableton Live con todo puesto", p=project)] if project else []),
        t("  drums.mid             drums with the real timing (microtiming included) and tempo map",
          "  drums.mid             batería con el timing real (microtiming incluido) y tempo map"),
        t("  drums_quantized.mid   the same drums quantized, to edit the pattern",
          "  drums_quantized.mid   la misma batería quantizada, para editar el patrón"),
        t("  bass.mid              transcribed bass line (if the track has a separable bass)",
          "  bass.mid              línea de bajo transcrita (si el tema tiene bajo separable)"),
        t("  groove_template.mid   groove template", "  groove_template.mid   plantilla de groove"),
        t("  groove.json           the groove for 'Apply groove' in the app",
          "  groove.json           el groove para 'Aplicar groove' en la app"),
        "  stems/*.flac          "
        + (", ".join(stems) if stems else t("(no stems: analysed without Demucs)", "(sin stems: análisis sin Demucs)")),
        f"  {md:<22}" + t("the full report", "el reporte completo"),
        "",
        "Ableton Live",
        *(
            [
                t(f"  - Quickest: open {project}.als. It has the tempo, the stems, the MIDI and a locator",
                  f"  - Lo más rápido: abre {project}.als. Trae el tempo, los stems, los MIDI y un locator"),
                t("    on every section. The MIDI tracks have no instrument: put in your own. The original",
                  "    en cada sección. Las pistas MIDI no tienen instrumento: ponles el tuyo. La pista del"),
                t("    mix track is muted, to compare.", "    mix original está apagada, para comparar."),
            ]
            if project
            else []
        ),
        t("  - Stems: drag the .flac files to bar 1. Turn Warp off (or Warp in Complex mode with the",
          "  - Stems: arrastra los .flac al compás 1. Desactiva Warp (o Warp en modo Complex con el"),
        t("    project tempo equal to the track's): they are already aligned.",
          "    tempo del proyecto igual al del tema): ya están alineados."),
        t("  - MIDI: drag drums.mid and bass.mid to MIDI tracks at bar 1.",
          "  - MIDI: arrastra drums.mid y bass.mid a pistas MIDI en el compás 1."),
        t("  - Groove: drag groove_template.mid to a clip and use right-click > Extract Groove(s);",
          "  - Groove: arrastra groove_template.mid a un clip y usa clic derecho > Extract Groove(s);"),
        t("    the groove lands in the Groove Pool, ready to apply to your clips.",
          "    el groove queda en el Groove Pool para aplicarlo a tus clips."),
        "",
        "FL Studio",
        t("  - Set the project tempo, drag the .flac files to the Playlist at the start of bar 1.",
          "  - Pon el tempo del proyecto, arrastra los .flac a la Playlist al inicio del compás 1."),
        t("  - File > Import > MIDI file with drums.mid or bass.mid.",
          "  - File > Import > MIDI file con drums.mid o bass.mid."),
        t("  - For your own patterns use 'Apply groove' in the app (FL does not read Ableton grooves).",
          "  - Para tus propios patrones usa 'Aplicar groove' en la app (FL no lee grooves de Ableton)."),
    ]  # fmt: skip
    if bpm and not constant:
        lines += [
            "",
            t("Tempo that breathes", "Tempo que respira"),
            t("  This track has no steady tempo. The MIDI files carry the full tempo map: in Ableton,",
              "  Este tema no tiene tempo constante. Los MIDI traen el tempo map completo: en Ableton,"),
            t("  import drums.mid first so the project takes that tempo, and leave the stems unwarped.",
              "  importa primero drums.mid para que el proyecto tome ese tempo y deja los stems sin Warp."),
        ]  # fmt: skip
    return "\n".join(lines) + "\n"
