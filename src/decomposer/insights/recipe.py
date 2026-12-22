"""SoundRecipe: the steps to rebuild a track's feel in a DAW, from what was measured.

Attributes and settings, never brands or presets the analysis cannot know (PLAN §2). A step only appears
when its measurement has some confidence.
"""

from __future__ import annotations

from typing import Any

from decomposer.i18n import t
from decomposer.insights.text import STEMS_ES, bars, dig, key_name, measured, num, signed, stem

MIN_CONFIDENCE = 0.4
STEP_ON = 0.5  # share of bars with a hit for a 16th to belong to the pattern


def inst_name(inst: str) -> str:
    return {
        "kick": "Kick",
        "snare": "Clap / snare",
        "hihat": "Hats",
        "perc": t("Percussion", "Percusión"),
    }.get(inst, inst)


def sharp(note: str | None) -> str:
    return (note or "").replace("#", "♯")


def step_names(occ: list[float], per_beat: int = 4) -> str:
    """Steps of the bar the way producers count them: 1, 1e, 1&, 1a, 2 ... or 1, 1t, 1l in triplets."""
    parts = ("", "e", "&", "a") if per_beat == 4 else ("", "t", "l")
    on = [i for i, v in enumerate(occ) if v >= STEP_ON]
    if not on:
        return ""
    names = [f"{i // per_beat + 1}{parts[i % per_beat]}" for i in on]
    if on == list(range(0, len(occ), per_beat)):
        return t("on every beat", "en todos los tiempos")
    if per_beat == 4 and on == list(range(2, len(occ), 4)):
        return t("on the offbeats (&)", "en los contratiempos (&)")
    return t("on {steps}", "en {steps}", steps=", ".join(names))


def recipe(r: dict[str, Any]) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []

    def add(group: str, title: str, detail: str, confidence: float) -> None:
        if confidence >= MIN_CONFIDENCE:
            steps.append(
                {
                    "group": group,
                    "title": title,
                    "detail": detail,
                    "confidence": round(confidence, 3),
                }
            )

    project = t("Project", "Proyecto")
    bpm, c = measured(r, "tempo", "bpm")
    if bpm is not None:
        metre = dig(r, "tempo", "time_signature") or "4/4"
        add(project, "Tempo", t("Set the project to {bpm} BPM, {metre}.",
                                "Pon el proyecto a {bpm} BPM, {metre}.", bpm=num(bpm, 2), metre=metre), c)  # fmt: skip
    key, c = measured(r, "key", "key")
    if key is not None:
        add(project, t("Key", "Tonalidad"), t("Work in {key} ({camelot}).", "Trabaja en {key} ({camelot}).",
                                              key=key_name(key), camelot=dig(r, "key", "camelot")), c)  # fmt: skip

    _drums(r, add)
    _bass(r, add)
    _mix(r, add)
    _form(r, add)
    return {"steps": steps}


def _drums(r: dict, add) -> None:
    group = t("Drums", "Batería")
    dominant = dig(r, "patterns", "dominant") or {}
    per_beat = dig(r, "patterns", "steps_per_beat") or 4
    for inst in ("kick", "snare", "hihat"):
        # Against the strongest step of the instrument: how loud it is overall is not the question.
        steps = dominant.get(inst) or []
        top = max(steps, default=0.0)
        steps = [v / top for v in steps] if top >= 0.25 else []
        where = step_names(steps, per_beat)
        if where:
            # As sure as it is repeated: how often those steps really sound.
            hits = [v for v in dominant[inst] if v >= STEP_ON * top]
            add(
                group,
                inst_name(inst),
                f"{inst_name(inst)} {where}.",
                min(1.0, sum(hits) / len(hits)),
            )
    feel, cf = measured(r, "groove", "feel")
    swing, cs = measured(r, "groove", "swing_16")
    if feel == "ternary":
        add(
            group,
            "Feel",
            t(
                "Program in triplets or use a shuffle groove: the track is ternary.",
                "Programa en tresillos o usa un groove de shuffle: el tema es ternario.",
            ),
            cf,
        )
    elif swing is not None:
        text = (
            t(
                "16th swing at {s} % (50 % is straight). In Ableton: the groove from the package or "
                "'Swing 16ths {s}'; in FL, the Channel Rack Swing does not use the same scale: "
                "apply the groove from Downloads.",
                "Swing de semicorcheas al {s} % (50 % es recto). En Ableton: groove del paquete o "
                "'Swing 16ths {s}'; en FL, el Swing del Channel Rack no usa la misma escala: "
                "aplica el groove desde Descargas.",
                s=num(swing, 0),
            )
            if swing >= 51.5
            else t("Straight 16ths: no swing.", "Semicorcheas rectas: sin swing.")
        )
        add(group, "Swing", text, cs)
        by_inst = {i["instrument"]: i for i in dig(r, "groove", "instruments") or []}
        (hat, ch), (perc, cp) = (measured(by_inst, x, "swing_16") for x in ("hihat", "perc"))
        if hat is not None and perc is not None and abs(perc - hat) >= 2.5:
            add(group, t("Swing per layer", "Swing por capa"),
                t("Not everything has the same swing: hats at {h} % and percussion at {p} %. "
                  "Use a different groove for each group.",
                  "No todo lleva el mismo swing: hats al {h} % y percusión al {p} %. "
                  "Usa un groove distinto para cada grupo.", h=num(hat, 0), p=num(perc, 0)), min(ch, cp))  # fmt: skip
    for inst in ("snare", "hihat", "perc"):
        ms, c = measured(r, "groove", "relative_offsets_ms", f"{inst}_vs_kick")
        if ms is not None and abs(ms) >= 3:
            way = t("behind", "atrasado") if ms > 0 else t("ahead of", "adelantado")
            add(group, t("Placement: {inst}", "Posición: {inst}", inst=inst_name(inst).lower()),
                t("It sits {ms} ms {way} the kick: Track Delay of {delay} ms.",
                  "Va {ms} ms {way} respecto del kick: Track Delay de {delay} ms.",
                  ms=num(abs(ms), 0), way=way, delay=signed(ms, 0)), c)  # fmt: skip
    human, c = measured(r, "groove", "humanization_ms")
    if human is not None:
        add(group, t("Humanization", "Humanización"),
            t("Shift the hits at random by about ±{ms} ms.", "Mueve los golpes al azar unos ±{ms} ms.",
              ms=num(human, 0))
            if human >= 2 else t("On the grid: do not humanize.", "A la cuadrícula: no humanices."),
            c)  # fmt: skip


def _bass(r: dict, add) -> None:
    b = r.get("bassline")
    if not b:
        return
    group = t("Bass", "Bajo")
    move, c = measured(r, "bassline", "movement")
    kinds = {
        "pedal": t("an almost fixed note", "una nota casi fija"),
        "riff": t("a short repeating riff", "un riff corto que se repite"),
        "walking": t("a line that walks by steps", "una línea que camina por grados"),
        "melodic": t("a melodic line", "una línea melódica"),
    }
    top = [
        k
        for k, v in sorted((b.get("root_histogram") or {}).items(), key=lambda x: -x[1])
        if v >= 0.08
    ]
    lo, hi = b.get("range") or (None, None)
    if move is not None and top:
        notes = ", ".join(sharp(n) for n in top[:5])
        add(group, t("Line", "Línea"),
            t("Write {kind} with {notes}, between {lo} and {hi}. It is in bass.mid.",
              "Escribe {kind} con {notes}, entre {lo} y {hi}. Está en bass.mid.",
              kind=kinds.get(move, move), notes=notes, lo=sharp(lo), hi=sharp(hi)), c)  # fmt: skip
    role, c = measured(r, "pocket", "role")
    if role is not None:
        text = {
            "locked_to_kick": t("The notes land with the kick.", "Las notas caen con el kick."),
            "offbeat": t(
                "The notes land on the offbeat: the kick stays free.",
                "Las notas caen en el contratiempo: el kick queda libre.",
            ),
            "independent": t(
                "The line does not follow the kick: let them cross and solve the clash with sidechain.",
                "La línea no sigue al kick: deja que se crucen y resuelve el choque con sidechain.",
            ),
        }.get(role)
        if text:
            add(group, t("Against the kick", "Relación con el kick"), text, c)


def _mix(r: dict, add) -> None:
    group = t("Mix", "Mezcla")
    sc, c = measured(r, "sound", "sidechain", "detected")
    s = dig(r, "sound", "sidechain") or {}
    if sc and s.get("depth_db") is not None:
        target = (
            stem(s["target"])
            if s.get("target") in STEMS_ES
            else t("bass and synths", "bajo y synths")
        )
        add(group, "Sidechain",
            t("Compressor sidechained from the kick on {target}: fastest attack, threshold "
              "down to about {db} dB of gain reduction and release near {ms} ms.",
              "Compresor con sidechain del kick en {target}: ataque al mínimo, threshold "
              "hasta ver unos {db} dB de reducción y release cerca de {ms} ms.",
              target=target, db=num(abs(s["depth_db"]), 0), ms=num(s["release_ms"], 0)), c)  # fmt: skip
    mono, c = measured(r, "sound", "stereo", "sub_mono")
    if mono:
        add(
            group,
            t("Mono sub", "Sub en mono"),
            t(
                "Everything below 120 Hz in the centre (Utility → Bass Mono).",
                "Todo lo que está debajo de 120 Hz al centro (Utility → Bass Mono).",
            ),
            c,
        )
    width = dig(r, "sound", "stereo", "width")
    if width is not None:
        w = num(width * 100, 0)
        text = (
            t("Narrow image ({w} %)", "Imagen angosta ({w} %)", w=w)
            if width < 0.25
            else t("Moderate image ({w} %)", "Imagen moderada ({w} %)", w=w)
            if width < 0.55
            else t("Very wide image ({w} %)", "Imagen muy abierta ({w} %)", w=w)
        )
        add(
            group,
            t("Stereo", "Estéreo"),
            text
            + t(": open up synths and FX, not the foundation.", ": abre synths y FX, no la base."),
            0.8,
        )
    who, c = measured(r, "roles", "protagonist")
    if who is not None:
        add(
            group,
            t("Lead element", "Protagonista"),
            t(
                "Leading after the drums: {who}. Mix around that.",
                "Después de la batería manda: {who}. Mezcla alrededor de eso.",
                who=stem(who),
            ),
            c,
        )
    lufs, c = measured(r, "loudness", "integrated_lufs")
    if lufs is not None:
        add(
            group,
            t("Final loudness", "Loudness final"),
            t(
                "The finished track sits at {lufs} LUFS. Get there at the end, not while mixing.",
                "El tema terminado está a {lufs} LUFS. Llega ahí al final, no mezclando.",
                lufs=num(lufs),
            ),
            c,
        )


def _form(r: dict, add) -> None:
    secs = dig(r, "arrangement", "sections") or []
    if not secs:
        return
    group = t("Arrangement", "Arreglo")
    conf = sum(s["confidence"] for s in secs) / len(secs)
    for s in secs:
        n = s["end_bar"] - s["start_bar"]
        ins = ", ".join(stem(x) for x in s.get("layers_in") or [])
        outs = ", ".join(stem(x) for x in s.get("layers_out") or [])
        moves = "; ".join(
            x
            for x in (
                t("in: {x}", "entra: {x}", x=ins) if ins else "",
                t("out: {x}", "sale: {x}", x=outs) if outs else "",
            )
            if x
        )
        add(group, s["name"],
            t("{bars} from bar {bar}", "{bars} desde el compás {bar}", bars=bars(n), bar=s["start_bar"] + 1)
            + (f" ({moves})." if moves else "."),
            max(conf, s["confidence"]))  # fmt: skip
