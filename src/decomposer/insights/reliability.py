"""How much to trust each kind of claim, in words a producer can use.

The numbers come from reliability.json (`decomposer eval reliability`). What has only been checked on made-up
audio, or not at all, is listed here and says so.
"""

from __future__ import annotations

import functools
import json
from importlib import resources
from typing import Any

from decomposer.i18n import pick

BASIS: dict[str, tuple[str, str]] = {
    "songs": (
        "Measured on real songs from 10 genres that were not used to design it",
        "Medido en canciones reales de 10 géneros que no se usaron para diseñarlo",
    ),
    "drummers": (
        "Measured with real drummers: what each one played is known",
        "Medido con bateristas reales: se sabe qué tocó cada uno",
    ),
    "standard": (
        "A direct measurement against a standard, not an estimate",
        "Medición directa con un estándar, no una estimación",
    ),
    "rendered": (
        "Measured with tracks rendered from MIDI: every note is known, but it is not a recording",
        "Medido con temas generados desde MIDI: se sabe cada nota, pero no es una grabación",
    ),
    "synthetic": (
        "Checked only on made-up audio, where the answer is known",
        "Comprobado solo con audio fabricado, donde se sabe la respuesta",
    ),
    "none": (
        "Not measured yet: listen before you trust it",
        "Sin medir todavía: escúchalo antes de fiarte",
    ),
}

# claim, (label), basis when there is no measurement, (what it means): (English, Spanish)
CLAIMS: tuple[tuple[str, tuple[str, str], str, tuple[str, str]], ...] = (
    ("tempo.bpm", ("Tempo", "Tempo"), "synthetic",
     ("Gives the tempo a person would count", "Dice el tempo que contaría una persona")),
    ("tempo.metre", ("Time signature", "Compás"), "synthetic", ("Tells 4/4 from 3/4", "Distingue 4/4 de 3/4")),
    ("tempo.downbeat", ("Where the 1 falls", "Dónde cae el 1"), "synthetic",
     ("Bars start where they should", "Los compases empiezan donde deben")),
    ("key", ("Key", "Tonalidad"), "synthetic", ("Exact tonic and mode", "Tónica y modo exactos")),
    ("loudness", ("Loudness and peak", "Loudness y pico"), "standard",
     ("LUFS per ITU-R BS.1770", "LUFS según ITU-R BS.1770")),
    ("groove.feel", ("Feel", "Feel"), "synthetic", ("Straight or ternary", "Binario o ternario")),
    ("groove.swing_16", ("Swing", "Swing"), "synthetic",
     ("Within 2 points of what was played", "A menos de 2 puntos de lo que se tocó")),
    ("patterns.best", ("Pattern name", "Nombre del patrón"), "synthetic",
     ("When it names one, that is it", "Cuando pone un nombre, es ese")),
    ("drums.kick", ("Drums to MIDI", "Batería en MIDI"), "drummers",
     ("Kick, snare and hat hits detected correctly", "Golpes de kick, caja y hats bien detectados")),
    ("bassline.notes", ("Bass to MIDI", "Bajo en MIDI"), "synthetic",
     ("Bass notes with their pitch", "Notas del bajo con su altura")),
    ("pocket.role", ("Bass against the kick", "Bajo frente al kick"), "synthetic",
     ("Locked, on the offbeat or independent", "Pegado, en contratiempo o independiente")),
    ("arrangement.section", ("Sections", "Secciones"), "synthetic",
     ("Where each part starts and what it is", "Dónde empieza cada parte y qué es")),
    ("arrangement.transition", ("Transitions between sections", "Cambios entre secciones"), "none",
     ("Risers, filters, impacts", "Risers, filtros, impactos")),
    ("sound.sidechain", ("Sidechain", "Sidechain"), "synthetic",
     ("Whether something ducks with the kick, and by how much", "Si algo se agacha con el kick, y cuánto")),
    ("roles.protagonist", ("Lead element", "Quién manda"), "none",
     ("The leading element outside the drums", "El elemento protagonista fuera de la batería")),
    ("sound.brightness", ("Sound character", "Carácter del sonido"), "none",
     ("The words; the dB are measurements", "Las palabras; los dB sí son mediciones")),
)  # fmt: skip


@functools.lru_cache(maxsize=1)
def measured() -> dict[str, dict[str, Any]]:
    f = resources.files("decomposer.insights").joinpath("reliability.json")
    return json.loads(f.read_text())


def grade(right: float | None, basis: str) -> str:
    """'alta', 'media', 'baja' or 'sin medir': values of the UI contract, in every language (docs/api.md)."""
    if basis == "standard":
        return "alta"
    if right is None or basis in ("synthetic", "none"):
        return "sin medir"
    return "alta" if right >= 0.85 else "media" if right >= 0.6 else "baja"


def table() -> dict[str, Any]:
    rows = []
    for claim, label, fallback, meaning in CLAIMS:  # in the language of the request
        m = measured().get(claim, {})
        basis = m.get("basis", fallback)
        rows.append(
            {
                "claim": claim,
                "label": pick(*label),
                "meaning": pick(*meaning),
                "basis": basis,
                "basis_text": pick(*BASIS[basis]),
                "grade": grade(m.get("right"), basis),
                "right": m.get("right"),
                "near": m.get("near"),
                "n": m.get("n"),
                "genres": m.get("genres") or {},
                "levels": m.get("levels") or [],
                "electronic": m.get("electronic"),
            }
        )
    return {"claims": rows}
