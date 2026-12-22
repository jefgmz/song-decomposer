"""SongReport: the stable JSON contract, and its Markdown rendering in producer language (current language).

Wording follows confidence (PLAN §3): high → stated, medium → "probably", low → left out of
the narrative and only shown in the data tables.
"""

from __future__ import annotations

from pydantic import BaseModel

from decomposer import __version__
from decomposer.analyzers.arrangement import ArrangementReport, render_markdown_arrangement
from decomposer.analyzers.bassline import BasslineReport, render_markdown_bassline
from decomposer.analyzers.grid import TempoReport
from decomposer.analyzers.groove import GrooveReport
from decomposer.analyzers.patterns import PatternReport
from decomposer.analyzers.pocket import PocketReport
from decomposer.analyzers.roles import RolesReport, render_markdown_roles
from decomposer.analyzers.sound import SoundReport, render_markdown_sound
from decomposer.analyzers.tonal import KeyReport, LoudnessReport
from decomposer.core.measure import Measured
from decomposer.i18n import t as tr

SCHEMA_VERSION = "0.2"  # 0.2: arrangement, roles, sound, bassline (docs/api.md)


class SourceInfo(BaseModel):
    file: str
    duration_s: float
    sample_rate: int
    fingerprint: str


class VoiceGroupReport(BaseModel):
    """A group of snare-band hits that sound alike (DrumVoices), and the role it was given."""

    role: str  # "snare" | "perc"
    hits: int
    centroid_hz: float
    noisiness: (
        float  # log10 spectral flatness, 600 Hz - 8 kHz: near 0 = noise, very negative = tonal
    )
    role_score: float  # how well it fills a known pattern's snare steps (0..1)
    occupancy: list[float] = []  # per 16th of the bar: fraction of bars with a hit


class Alignment(BaseModel):
    # Second of the audio where bar 1 of the MIDI files starts (≤ 0: the bar containing the audio start)
    bar_one_audio_s: float


class SongReport(BaseModel):
    schema_version: str = SCHEMA_VERSION
    generator: str = f"song-decomposer {__version__}"
    source: SourceInfo
    separation: str | None
    drum_method: str | None
    analyzers: dict[str, str]
    tempo: TempoReport | None = None
    key: KeyReport | None = None
    loudness: LoudnessReport | None = None
    groove: GrooveReport | None = None
    patterns: PatternReport | None = None
    pocket: PocketReport | None = None
    arrangement: ArrangementReport | None = None
    roles: RolesReport | None = None
    sound: SoundReport | None = None
    bassline: BasslineReport | None = None
    voices: list[VoiceGroupReport] = []
    alignment: Alignment | None = None
    artifacts: dict[str, str] = {}
    skipped: dict[str, str] = {}
    notes: list[str] = []


# ---------------------------------------------------------------- markdown

# log10 spectral flatness (600 Hz - 8 kHz). Measured on the first real tracks: claps -0.38..-0.75
# (noise plus body and reverb), congas / toms -0.82..-1.5 (eval-notes, finding 19).
NOISY_FLATNESS = -0.45
TONAL_FLATNESS = -0.8
MIN_VOICE_SHARE = 0.02  # groups under 2% of the mid-band hits are left out of the table


def _character(flatness: float) -> str:
    if flatness > NOISY_FLATNESS:
        return tr("noisy (clap, shaker, snare)", "ruidoso (clap, shaker, snare)")
    if flatness > TONAL_FLATNESS:
        return tr(
            "mixed (body + noise: clap with body, rim, perc)",
            "mixto (cuerpo + ruido: clap con cuerpo, rim, perc)",
        )
    return tr("tonal (conga, bongo, tom, stab)", "tonal (conga, bongó, tom, stab)")


def _mini_pattern(occ: list[float]) -> str:
    """One character per 16th: █ most bars, ▓ often, ░ sometimes, · never."""
    return "".join("█" if o >= 0.6 else "▓" if o >= 0.3 else "░" if o >= 0.1 else "·" for o in occ)


def _instrument(x: str) -> str:
    return {
        "kick": "Kick",
        "snare": "Snare / clap",
        "hihat": tr("Hi-hats / cymbals", "Hi-hats / platillos"),
        "perc": tr("Percussion", "Percusión"),
    }.get(x, x)


def _placement(x: str) -> str:
    return {
        "laid_back": tr("behind (laid-back)", "detrás (laid-back)"),
        "on_grid": tr("on the grid", "en el grid"),
        "ahead": tr("ahead (pushing)", "adelante (empuja)"),
    }.get(x, x)


def _style(x: str) -> str:
    return {
        "quantized": tr("quantized / programmed", "quantizado / programado"),
        "lightly_humanized": tr("lightly humanized", "levemente humanizado"),
        "human": tr("played live (human)", "tocado en vivo (humano)"),
    }.get(x, x)


def _role(x: str) -> str:
    return {
        "locked_to_kick": tr(
            "locked to the kick (rhythmic foundation)", "pegado al kick (fundamento rítmico)"
        ),
        "offbeat": tr(
            "on the offbeat (house / tech house style)",
            "en contratiempo (estilo house / tech house)",
        ),
        "independent": tr(
            "independent of the kick (counterpoint / melodic line)",
            "independiente del kick (contrapunto / línea melódica)",
        ),
    }.get(x, x)


def _hedge(m: Measured, text: str) -> str | None:
    if m.tier == "high":
        return text
    if m.tier == "medium":
        return tr("{x} (probably)", "probablemente {y}", x=text, y=f"{text[0].lower()}{text[1:]}")
    return None


def _dots(c: float) -> str:
    return "●●●" if c >= 0.8 else "●●○" if c >= 0.5 else "●○○"


def _ms(x: float) -> str:
    return f"{x:+.1f} ms"


def render_markdown(r: SongReport) -> str:
    out: list[str] = [f"# {r.source.file}", ""]
    out.append(
        tr(
            "Length {length} · separation: `{sep}` · drums: `{drums}` · {gen}",
            "Duración {length} · separación: `{sep}` · batería: `{drums}` · {gen}",
            length=f"{int(r.source.duration_s // 60)}:{r.source.duration_s % 60:04.1f}",
            sep=r.separation,
            drums=r.drum_method,
            gen=r.generator,
        )
    )
    out += [
        "",
        tr(
            "Confidence: ●●● high · ●●○ medium · ●○○ low (not stated in the text).",
            "Confianza: ●●● alta · ●●○ media · ●○○ baja (no se afirma en el texto).",
        ),
        "",
    ]

    # Summary in producer language.
    summary: list[str] = []
    if r.tempo:
        tp = r.tempo
        if tp.click_locked.value:
            s = _hedge(
                tp.bpm,
                tr(
                    "**{bpm} BPM**, steady tempo (recorded to a click or in a DAW)",
                    "**{bpm} BPM**, tempo constante (grabado a click o en DAW)",
                    bpm=f"{tp.bpm.value:.2f}",
                ),
            )
        else:
            s = _hedge(
                tp.bpm,
                tr(
                    "**~{bpm} BPM** with a tempo that breathes (drift of {drift} ms): "
                    "played without a click or with tempo changes",
                    "**~{bpm} BPM** con tempo que respira (deriva de {drift} ms): "
                    "tocado sin click o con cambios de tempo",
                    bpm=f"{tp.bpm.value:.1f}",
                    drift=f"{tp.drift_ms:.0f}",
                ),
            )
        if s:
            summary.append(s)
    if r.key:
        s = _hedge(
            r.key.key,
            tr(
                "Key **{key}** ({camelot} on the Camelot wheel)",
                "Tonalidad **{key}** ({camelot} en Camelot)",
                key=r.key.key.value,
                camelot=r.key.camelot,
            ),
        )
        if s:
            summary.append(s)
    if r.patterns and r.patterns.best:
        s = _hedge(
            r.patterns.best,
            tr("Drum pattern: **{p}**", "Patrón de batería: **{p}**", p=r.patterns.best.note),
        )
        if s:
            summary.append(s)
    if r.groove:
        g = r.groove
        feel = (
            tr("ternary (shuffle / triplet)", "ternario (shuffle / tresillo)")
            if g.feel.value == "ternary"
            else tr("straight", "binario")
        )
        s = _hedge(g.feel, tr("{feel} feel", "Feel {feel}", feel=feel))
        if s:
            summary.append(s)
        if g.swing_16 and g.swing_16.value >= 52:
            s = _hedge(
                g.swing_16,
                tr(
                    "16th swing **{s}%** (MPC/Ableton scale)",
                    "Swing de semicorcheas **{s}%** (escala MPC/Ableton)",
                    s=f"{g.swing_16.value:.0f}",
                ),
            )
            if s:
                summary.append(s)
        elif g.swing_8 and g.feel.value == "binary" and g.swing_8.value >= 54:
            s = _hedge(
                g.swing_8,
                tr("8th swing **{s}%**", "Swing de corcheas **{s}%**", s=f"{g.swing_8.value:.0f}"),
            )
            if s:
                summary.append(s)
        s = _hedge(
            g.timing_style,
            tr(
                "Timing {style} (spread {ms} ms)",
                "Timing {style} (dispersión {ms} ms)",
                style=_style(g.timing_style.value),
                ms=f"{g.humanization_ms.value:.1f}",
            ),
        )
        if s:
            summary.append(s)
        for ig in g.instruments:
            if ig.instrument != "kick" and ig.placement != "on_grid":
                s = _hedge(
                    ig.offset_ms,
                    tr(
                        "{inst} {where}: {ms} against the kick",
                        "{inst} {where}: {ms} respecto del kick",
                        inst=_instrument(ig.instrument),
                        where=_placement(ig.placement),
                        ms=_ms(ig.offset_ms.value),
                    ),
                )
                if s:
                    summary.append(s)
            if ig.ghost_notes:
                summary.append(
                    tr(
                        "{n} ghost note{s} on the snare",
                        "{n} ghost notes en el snare",
                        s="" if ig.ghost_notes == 1 else "s",
                        n=ig.ghost_notes,
                    )
                )
    if r.pocket:
        s = _hedge(r.pocket.role, tr("Bass {role}", "Bajo {role}", role=_role(r.pocket.role.value)))
        if s and r.pocket.pocket_ms and r.pocket.role.value == "locked_to_kick":
            s += tr(
                ", {ms} against the kick",
                ", {ms} respecto del kick",
                ms=_ms(r.pocket.pocket_ms.value),
            )
        if s:
            summary.append(s)
    if r.loudness:
        lu = r.loudness.integrated_lufs.value
        flavour = (
            tr(
                "very loud master (club / current urban)",
                "master muy fuerte (club / urbano actual)",
            )
            if lu > -8
            else tr("loud master", "master fuerte")
            if lu > -11
            else tr(
                "moderate master (close to the streaming target)",
                "master moderado (cerca del objetivo de streaming)",
            )
            if lu > -16
            else tr("dynamic / unlimited master", "master dinámico / sin limitar")
        )
        summary.append(f"{lu:.1f} LUFS, true peak {r.loudness.true_peak_dbtp:.1f} dBTP: {flavour}")

    out.append(tr("## Summary", "## Resumen"))
    out += [f"- {s[0].upper()}{s[1:]}" for s in summary] or [
        tr("- (no claims with enough confidence)", "- (sin afirmaciones con confianza suficiente)")
    ]
    out.append("")

    head = tr("| Measure | Value | Confidence |", "| Medida | Valor | Confianza |")
    if r.tempo:
        tp = r.tempo
        yes = tr("yes", "sí") if tp.click_locked.value else "no"
        out += [
            tr("## Tempo and grid", "## Tempo y grid"),
            "",
            head,
            "|---|---|---|",
            f"| BPM | {tp.bpm.value:.2f} | {_dots(tp.bpm.confidence)} |",
            tr("| Alternatives | {x} | |", "| Alternativas | {x} | |",
               x=", ".join(f"{b:.1f}" for b in tp.alternatives_bpm) or "—"),
            tr("| Steady tempo | {yes} (drift {ms} ms) ", "| Tempo constante | {yes} (deriva {ms} ms) ",
               yes=yes, ms=f"{tp.drift_ms:.1f}") + f"| {_dots(tp.click_locked.confidence)} |",
            tr("| First downbeat | {s} s | {c} |", "| Primer downbeat | {s} s | {c} |",
               s=f"{tp.first_downbeat_s.value:.3f}", c=_dots(tp.first_downbeat_s.confidence)),
            tr("| Time signature | {x} (assumed) | |", "| Compás | {x} (asumido) | |", x=tp.time_signature),
            tr("| Microtiming reference | {x} | |", "| Referencia de microtiming | {x} | |", x=tp.anchor),
            "",
        ]  # fmt: skip

    if r.groove:
        g = r.groove
        out += ["## Groove (GrooveDNA)", "", head, "|---|---|---|"]
        out.append(f"| Feel | {g.feel.value} | {_dots(g.feel.confidence)} |")
        if g.swing_16:
            out.append(f"| Swing 16 | {g.swing_16.value:.1f}% | {_dots(g.swing_16.confidence)} |")
        if g.swing_8:
            out.append(f"| Swing 8 | {g.swing_8.value:.1f}% | {_dots(g.swing_8.confidence)} |")
        out.append(
            tr(
                "| Humanization | {ms} ms ({style}) | {c} |",
                "| Humanización | {ms} ms ({style}) | {c} |",
                ms=f"{g.humanization_ms.value:.2f}",
                style=_style(g.timing_style.value),
                c=_dots(g.humanization_ms.confidence),
            )
        )
        out += [
            "",
            tr(
                "| Instrument | Hits | Offset vs kick | Placement | Jitter | Swing 16 | By position |",
                "| Instrumento | Golpes | Offset vs kick | Ubicación | Jitter | Swing 16 | Por posición |",
            ),
            "|---|---|---|---|---|---|---|",
        ]
        for ig in g.instruments:
            pos = ", ".join(f"{p.label}: {_ms(p.offset_ms)} ({p.count})" for p in ig.positions)
            sw = ig.swing_16
            swing = f"{sw.value:.0f}% {_dots(sw.confidence)}" if sw is not None else "—"
            out.append(
                f"| {_instrument(ig.instrument)} | {ig.hits} | {_ms(ig.offset_ms.value)} "
                f"{_dots(ig.offset_ms.confidence)} | {_placement(ig.placement)} | {ig.jitter_ms:.1f} ms "
                f"| {swing} | {pos} |"
            )
        out.append("")

    if r.voices:
        out += [
            tr("## Voices: snare / clap vs percussion", "## Voces: snare / clap vs percusión"),
            "",
            tr(
                "Mid-band hits grouped by timbre. The snare is the group that plays the role of a known "
                "pattern (2 and 4, or 3 in half-time / one drop); the rest is percussion.",
                "Golpes de la banda media agrupados por timbre. El snare es el grupo que cumple el rol de "
                "un patrón conocido (2 y 4, o 3 en half-time / one drop); el resto es percusión.",
            ),
            "",
            tr(
                "| Role | Hits | Brightness | Character | Pattern (1 . . . 2 . . . 3 . . . 4 . . .) |",
                "| Rol | Golpes | Brillo | Carácter | Patrón (1 . . . 2 . . . 3 . . . 4 . . .) |",
            ),
            "|---|---|---|---|---|",
        ]
        total = sum(v.hits for v in r.voices)
        shown = [v for v in r.voices if v.role == "snare" or v.hits >= MIN_VOICE_SHARE * total]
        snare_first = sorted(shown, key=lambda v: (v.role != "snare", -v.hits))
        for v in snare_first:
            role = "**Snare / clap**" if v.role == "snare" else tr("Percussion", "Percusión")
            out.append(
                f"| {role} | {v.hits} | ~{v.centroid_hz:.0f} Hz | {_character(v.noisiness)} "
                f"| `{_mini_pattern(v.occupancy)}` |"
            )
        hidden = len(r.voices) - len(shown)
        if hidden:
            out.append("")
            out.append(
                tr(
                    "{n} more small groups (< 2% of the hits) are not shown.",
                    "Más {n} grupos pequeños (< 2% de los golpes) no se muestran.",
                    n=hidden,
                )
            )
        out.append("")

    if r.patterns and r.patterns.matches:
        p = r.patterns
        out += [tr("## Drum pattern", "## Patrón de batería"), ""]
        out += [f"{i + 1}. {m.label}: {m.score * 100:.0f}%" for i, m in enumerate(p.matches)]
        out.append("")
        out.append(tr("Active bars: {n}.", "Compases activos: {n}.", n=p.active_bars))
        if p.variation_bars:
            shown = ", ".join(map(str, p.variation_bars[:24])) + (
                " …" if len(p.variation_bars) > 24 else ""
            )
            out.append(
                tr(
                    "Bars with variations or fills: {x}.",
                    "Compases con variaciones o fills: {x}.",
                    x=shown,
                )
            )
        if p.hat_rolls.count:
            out.append(
                tr(
                    "Hi-hat rolls: {n} ({x}).",
                    "Rolls de hi-hat: {n} ({x}).",
                    n=p.hat_rolls.count,
                    x=", ".join(p.hat_rolls.subdivisions),
                )
            )
        out += [
            "",
            tr(
                "Dominant pattern (share of bars that hit each 16th):",
                "Patrón dominante (fracción de compases que golpean cada semicorchea):",
            ),
            "",
            "```",
        ]
        out.append(
            "          " + " ".join(f"{i + 1:<2}" if i % 4 == 0 else ". " for i in range(16))
        )
        for inst, occ in p.dominant.items():
            row = " ".join(
                "██" if v >= 0.75 else "▓▓" if v >= 0.5 else "░░" if v >= 0.2 else "··" for v in occ
            )
            out.append(f"{inst:<9} {row}")
        out += ["```", ""]

    if r.pocket:
        pk = r.pocket
        out += [
            tr("## Bass vs kick (PocketMeter)", "## Bajo vs kick (PocketMeter)"),
            "",
            tr("- Bass notes detected: {n}", "- Notas de bajo detectadas: {n}", n=pk.bass_onsets),
            tr("- Lock with the kick: {p}% {c}", "- Lock con el kick: {p}% {c}",
               p=f"{pk.lock_ratio.value * 100:.0f}", c=_dots(pk.lock_ratio.confidence)),
            tr("- On the offbeat: {p}%", "- En contratiempo: {p}%", p=f"{pk.offbeat_ratio * 100:.0f}"),
        ]  # fmt: skip
        if pk.pocket_ms:
            out.append(f"- Pocket: {_ms(pk.pocket_ms.value)} {_dots(pk.pocket_ms.confidence)}")
        out.append(
            tr(
                "- Role: {x} {c}",
                "- Rol: {x} {c}",
                x=_role(pk.role.value),
                c=_dots(pk.role.confidence),
            )
        )
        out.append("")

    if r.key or r.loudness:
        out += [tr("## Key and loudness", "## Tonalidad y loudness"), ""]
        if r.key:
            out.append(
                tr(
                    "- Key: {key} ({camelot}) {c}; alternatives: {alts}",
                    "- Tonalidad: {key} ({camelot}) {c}; alternativas: {alts}",
                    key=r.key.key.value,
                    camelot=r.key.camelot,
                    c=_dots(r.key.key.confidence),
                    alts=", ".join(r.key.alternatives),
                )
            )
        if r.loudness:
            lo = r.loudness
            out.append(
                f"- {lo.integrated_lufs.value:.1f} LUFS · TP {lo.true_peak_dbtp:.1f} dBTP · "
                f"LRA {lo.lra_lu:.1f} LU · PLR {lo.plr_db:.1f} dB · crest {lo.crest_db:.1f} dB"
            )
        out.append("")

    if r.arrangement is not None:
        out += [*render_markdown_arrangement(r.arrangement), ""]
    if r.roles is not None:
        out += [*render_markdown_roles(r.roles), ""]
    if r.sound is not None:
        out += [*render_markdown_sound(r.sound), ""]
    if r.bassline is not None:
        out += [*render_markdown_bassline(r.bassline), ""]

    if r.alignment or r.artifacts:
        out += [tr("## For your DAW", "## Para tu DAW"), ""]
        if r.alignment:
            lead_ms = max(0.0, -r.alignment.bar_one_audio_s) * 1000
            out.append(
                tr(
                    "- **Bar 1** of the MIDI files starts {ms} ms before the start of the audio. "
                    "The stems in the **DAW package** already carry that silence: drag MIDI and stems to bar 1 "
                    "and they line up. With the original audio, place it {ms} ms after bar 1.",
                    "- El **compás 1** de los MIDI empieza {ms} ms antes del inicio del audio. "
                    "Los stems del **paquete DAW** ya traen ese silencio: arrastra MIDI y stems al compás 1 "
                    "y quedan alineados. Con el audio original, colócalo "
                    "{ms} ms después del compás 1.",
                    ms=f"{lead_ms:.0f}",
                )
            )
        names = {
            "drums_midi": tr(
                "Drums with real microtiming (tempo map included). GM notes: kick 36, snare/clap 38, "
                "hats 42, percussion 63",
                "Batería con microtiming real (tempo map incluido). Notas GM: kick 36, snare/clap 38, "
                "hats 42, percusión 63",
            ),
            "drums_quantized_midi": tr(
                "Quantized drums, to edit the pattern", "Batería quantizada, para editar el patrón"
            ),
            "groove_template_midi": tr(
                "Groove template: in Ableton, right-click → Extract Groove(s)",
                "Plantilla de groove: en Ableton, clic derecho → Extract Groove(s)",
            ),
            "bass_midi": tr(
                "Transcribed bass line, with the same tempo map as the drums",
                "Línea de bajo transcrita, con el mismo tempo map que la batería",
            ),
            "stem_mix": tr("The original audio as MP3", "El audio original en MP3"),
            "stem_drums": tr("Drums stem (Demucs)", "Stem de batería (Demucs)"),
            "stem_bass": tr("Bass stem (Demucs)", "Stem de bajo (Demucs)"),
            "stem_vocals": tr("Vocals stem (Demucs)", "Stem de voces (Demucs)"),
            "stem_other": tr("Synths and FX stem (Demucs)", "Stem de synths y FX (Demucs)"),
            "peaks": tr("Waveform for the app", "Forma de onda para la app"),
            "groove_json": tr(
                "Groove as JSON, for `decomposer groove-apply` (FL Studio or another DAW)",
                "Groove en JSON, para `decomposer groove-apply` (FL Studio u otro DAW)",
            ),
        }
        for key, path in r.artifacts.items():
            out.append(f"- `{path}`: {names.get(key, key)}")
        out.append("")

    if r.skipped or r.notes:
        out += [tr("## Notes and limitations", "## Notas y limitaciones"), ""]
        out += [
            tr("- `{k}` skipped: {v}", "- `{k}` omitido: {v}", k=k, v=v)
            for k, v in r.skipped.items()
        ]
        out += [f"- {n}" for n in r.notes]
        out.append("")
    return "\n".join(out)
