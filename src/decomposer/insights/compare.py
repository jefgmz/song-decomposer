"""Your track (a) against a reference (b): what differs, how much it matters, what to do about it.

Tolerances are mixing-engineering rules of thumb, not measurements: a 1 dB difference in integrated
loudness or a couple of dB in an octave-wide band is within what two good masters of the same genre differ
by. They only decide the wording (match / close / far); the numbers are always shown.

Row `group` values ("Mezcla", "Dinámica", "Groove", "Armonía", "Arreglo", "Roles") are part of the UI contract
(docs/api.md) and stay the same in every language; labels, values and advice follow the request's language.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from statistics import median
from typing import Any

from decomposer.i18n import current
from decomposer.i18n import t as tr
from decomposer.insights.text import STEMS_ES, bars, dig, key_name, measured, num, signed, stem

MIN_CONFIDENCE = 0.5  # below this a difference is shown but never becomes advice
MAX_PRIORITIES = 5

BANDS = ("sub", "bass", "low_mid", "mid", "high_mid", "air")


def _band(name: str) -> tuple[str, str, str]:
    """Row label, the band as a noun in a sentence, and what to move in it."""
    return {
        "sub": (tr("Sub (20–60 Hz)", "Sub (20–60 Hz)"), tr("sub", "el sub"),
                tr("the bass or the kick's tail", "el bajo o la cola del kick")),
        "bass": (tr("Lows (60–250 Hz)", "Graves (60–250 Hz)"), tr("lows", "los graves"),
                 tr("the bass and the body of the kick", "el bajo y el cuerpo del kick")),
        "low_mid": (tr("Low mids (250–500 Hz)", "Medios graves (250–500 Hz)"), tr("low mids", "los medios graves"),
                    tr("the synths and the body of the bass", "los synths y el cuerpo del bajo")),
        "mid": (tr("Mids (500 Hz–2 kHz)", "Medios (500 Hz–2 kHz)"), tr("mids", "los medios"),
                tr("the synths, the vocals and the clap", "los synths, las voces y el clap")),
        "high_mid": (tr("High mids (2–6 kHz)", "Medios agudos (2–6 kHz)"), tr("high mids", "los medios agudos"),
                     tr("the clap, the hats and the presence of the vocals",
                       "el clap, los hats y la presencia de las voces")),
        "air": (tr("Air (6–20 kHz)", "Aire (6–20 kHz)"), tr("air", "el aire"),
                tr("the hats, the cymbals and the shine of the master",
                   "los hats, los platillos y el brillo del master")),
    }[name]  # fmt: skip


def _status(diff: float, close: float, far: float) -> str:
    return "match" if abs(diff) <= close else "close" if abs(diff) <= far else "far"


class _Table:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.weights: dict[str, float] = {}
        self.numbers: dict[str, tuple[float, float, Callable[[float], str]]] = {}

    def number(self, key: str, a: float, b: float, show: Callable[[float], str]) -> None:
        """The values behind a row, for the range of a profile."""
        self.numbers[key] = (a, b, show)

    def add(
        self, key: str, group: str, label: str, a: str, b: str, status: str,
        advice: str | None = None, confidence: float = 1.0, weight: float = 0.0,
    ) -> None:  # fmt: skip
        if confidence < MIN_CONFIDENCE or status == "match":
            advice = None
        self.rows.append(
            {"key": key, "group": group, "label": label, "a": a, "b": b, "status": status,
             "advice": advice, "confidence": round(confidence, 3)}
        )  # fmt: skip
        if advice and status == "far":
            self.weights[key] = weight


def camelot_relation(a: str | None, b: str | None) -> str | None:
    """How well two Camelot codes mix."""
    if not a or not b:
        return None
    na, la, nb, lb = int(a[:-1]), a[-1], int(b[:-1]), b[-1]
    step = min((na - nb) % 12, (nb - na) % 12)
    if step == 0:
        return (
            tr("same key", "misma tonalidad")
            if la == lb
            else tr("relative major/minor: they mix well", "relativa mayor/menor: se mezclan bien")
        )
    if step == 1 and la == lb:
        return tr(
            "neighbours on the Camelot wheel: they mix well",
            "vecinas en la rueda Camelot: se mezclan bien",
        )
    return tr(
        "not compatible on the Camelot wheel for mixing one over the other",
        "no son compatibles en la rueda Camelot para mezclar una sobre otra",
    )


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """rows, priorities, spectrum, arrangement and gain match between two reports."""
    out, _ = _compare(a, b)
    return out


def _compare(a: dict[str, Any], b: dict[str, Any]) -> tuple[dict[str, Any], _Table]:
    t = _Table()
    la, lb = (measured(r, "loudness", "integrated_lufs")[0] for r in (a, b))
    gain = {"a": 0.0, "b": 0.0}
    if la is not None and lb is not None:
        gain["a" if la > lb else "b"] = round(-abs(la - lb), 2)
        _loudness(t, a, b, la, lb)
    spectrum = _spectrum(t, a, b)
    _space(t, a, b)
    _groove(t, a, b)
    _harmony(t, a, b)
    summary = _arrangement(t, a, b)
    _roles(t, a, b)

    for r in t.rows:
        r["range"] = None
    return {
        "gain_match_db": gain,
        "priorities": _priorities(t),
        "rows": t.rows,
        "spectrum": spectrum,
        "arrangement": {"summary": summary},
    }, t


def _priorities(t: _Table) -> list[dict[str, str]]:
    advice = {r["key"]: r["advice"] for r in t.rows}
    ranked = sorted(t.weights, key=lambda k: -t.weights[k])[:MAX_PRIORITIES]
    return [{"text": advice[k], "row": k} for k in ranked]


# ---------------------------------------------------------------- several references

MIN_FOR_RANGE = 3  # with two references "between them" says nothing about the genre


def _middle(values: list[Any]) -> Any:
    """Median of numbers, most common of the rest, field by field through dicts and equal lists."""
    values = [v for v in values if v is not None]
    if not values:
        return None
    first = values[0]
    if isinstance(first, dict):
        dicts = [v for v in values if isinstance(v, dict)]
        return {k: _middle([d.get(k) for d in dicts]) for k in first}
    if isinstance(first, list):
        lists = [v for v in values if isinstance(v, list) and len(v) == len(first)]
        return [_middle(list(x)) for x in zip(*lists, strict=True)]
    if isinstance(first, bool) or not isinstance(first, (int, float)):
        return (
            Counter(map(str, values)).most_common(1)[0][0] == "True"
            if isinstance(first, bool)
            else (Counter(values).most_common(1)[0][0])
        )
    return float(median(values))


def closest(refs: list[dict[str, Any]]) -> int:
    """The reference nearest to the middle of all of them, by tonal balance and loudness."""

    def features(r: dict[str, Any]) -> list[float]:
        bands = dig(r, "sound", "spectral_balance", "bands") or []
        lufs = measured(r, "loudness", "integrated_lufs")[0]
        return [x["db"] for x in bands] + [lufs if lufs is not None else 0.0]

    f = [features(r) for r in refs]
    if len({len(x) for x in f}) != 1:
        return 0
    mid = [median(x) for x in zip(*f, strict=True)]
    dist = [sum((v - m) ** 2 for v, m in zip(x, mid, strict=True)) for x in f]
    return dist.index(min(dist))


def compare_with_profile(a: dict[str, Any], refs: list[dict[str, Any]]) -> dict[str, Any]:
    """`a` against the middle of several references, judged by how much they differ among themselves.

    That replaces the rule-of-thumb tolerances where it can: a value inside what the references do is
    fine however far it is from their median. Sections, the harmony rows and the gain match come from the
    reference closest to the middle, since there is no such thing as an average arrangement.
    """
    near = refs[closest(refs)]
    mid = _middle(refs)
    for whole in ("arrangement", "key", "bassline", "patterns", "pocket"):
        mid[whole] = near.get(whole)
    if dig(mid, "sound", "sidechain"):
        mid["sound"]["sidechain"]["target"] = None  # each reference may pump something else
    out, t = _compare(a, mid)
    out["gain_match_db"] = _compare(a, near)[0]["gain_match_db"]
    each = [_compare(a, r)[1].numbers for r in refs]
    for row in t.rows:
        key = row["key"]
        vals = [n[key][1] for n in each if key in n]
        if key not in t.numbers or len(vals) < 2:
            continue
        x, _, show = t.numbers[key]
        lo, hi = min(vals), max(vals)
        pos = (x - lo) / (hi - lo) if hi > lo else (0.5 if x == lo else float(x > lo) * 2 - 0.5)
        row["range"] = {"lo": show(lo), "hi": show(hi), "a_pos": round(pos, 3)}
        if len(vals) >= MIN_FOR_RANGE and lo <= x <= hi:
            row["status"], row["advice"] = "match", None
            t.weights.pop(key, None)
    for band in out["spectrum"]:
        vals = [n[f"band_{band['name']}"][1] for n in each if f"band_{band['name']}" in n]
        band["b_lo_db"], band["b_hi_db"] = (min(vals), max(vals)) if vals else (None, None)
    out["priorities"] = _priorities(t)
    return out


def _loudness(t: _Table, a: dict, b: dict, la: float, lb: float) -> None:
    d = la - lb
    if d < 0:
        tip = tr(
            "Your track is {db} dB quieter. If it is not mastered yet that is normal: compare with the "
            "volume matched and leave loudness for the end.",
            "Tu tema suena {db} dB más bajo. Si todavía no está masterizado es normal: compara con el "
            "volumen igualado y deja la loudness para el final.",
            db=num(-d),
        )
    else:
        tip = tr(
            "Your track is {db} dB louder than the reference: check that the limiter is not killing the punch.",
            "Tu tema va {db} dB más fuerte que la referencia: revisa que el limitador no mate la pegada.",
            db=num(d),
        )
    t.number("loudness", la, lb, lambda v: f"{num(v)} LUFS")
    t.add("loudness", "Dinámica", tr("Integrated loudness", "Loudness integrada"), f"{num(la)} LUFS", f"{num(lb)} LUFS",
          _status(d, 1.0, 2.5), tip, weight=abs(d) * 0.6)  # fmt: skip

    ca, cb = (dig(r, "loudness", "plr_db") for r in (a, b))
    if ca is not None and cb is not None:
        d = ca - cb
        tip = (
            tr("Less dynamic than the reference: ease off the limiter or the master compression.",
               "Tiene menos dinámica que la referencia: afloja el limitador o la compresión del master.")
            if d < 0
            else tr("More dynamic: there is room for more limiting, or loose peaks worth taming first.",
                    "Tiene más dinámica: hay margen para más limitador, o picos sueltos que conviene controlar antes.")
        )  # fmt: skip
        t.number("dynamics", ca, cb, lambda v: f"{num(v)} dB")
        label = tr("Dynamics (peak to loudness)", "Dinámica (pico a loudness)")
        t.add("dynamics", "Dinámica", label, f"{num(ca)} dB", f"{num(cb)} dB",
              _status(d, 1.5, 3.0), tip, weight=abs(d) * 0.8)  # fmt: skip
    pa, pb = (dig(r, "loudness", "true_peak_dbtp") for r in (a, b))
    if pa is not None and pb is not None:
        over = pa > 0.0
        # Measured on the uploaded file: an MP3 overshoots its own master, so this is never urgent.
        tip = tr(
            "Peaks go over 0 dBTP: lower the limiter ceiling to −1 dBTP so it does not clip when encoded.",
            "Los picos pasan de 0 dBTP: baja el techo del limitador a −1 dBTP para que no recorte al codificar.",
        )
        t.add("true_peak", "Dinámica", "True peak", f"{num(pa)} dBTP", f"{num(pb)} dBTP",
              "close" if over else "info", tip if over else None)  # fmt: skip
    xa, xb = (dig(r, "sound", "dynamics", "punch") for r in (a, b))
    if xa is not None and xb is not None:
        d = xa - xb
        tip = (
            tr("The drums have less attack than the reference: a compressor with a slower attack or a transient "
               "shaper.",
               "La batería tiene menos ataque que la referencia: compresor con ataque más lento o un transient shaper.")
            if d < 0
            else tr("The drums have more attack than the reference: if they sound dry, add body with parallel "
                    "compression.",
                    "La batería tiene más ataque que la referencia: si suena seca, dale cuerpo con compresión "
                    "paralela.")
        )  # fmt: skip
        # punch is not calibrated against listeners (finding 22): never above "probably".
        t.number("punch", xa, xb, lambda v: num(v, 2))
        t.add("punch", "Dinámica", tr("Drum punch", "Pegada de la batería"), num(xa, 2), num(xb, 2),
              _status(d, 0.08, 0.18), tip, 0.54, abs(d) * 10)  # fmt: skip


def _spectrum(t: _Table, a: dict, b: dict) -> list[dict[str, Any]]:
    ba, bb = (
        {x["name"]: x for x in dig(r, "sound", "spectral_balance", "bands") or []} for r in (a, b)
    )
    out = []
    for name in BANDS:
        if name not in ba or name not in bb:
            continue
        x, y = ba[name], bb[name]
        d = x["db"] - y["db"]
        out.append(
            {"name": name, "lo_hz": x["lo_hz"], "hi_hz": x["hi_hz"], "a_db": x["db"], "b_db": y["db"],
             "diff_db": round(d, 2)}
        )  # fmt: skip
        label, noun, where = _band(name)
        if current() == "es":  # Spanish agrees verb and article with the band
            plural = noun.startswith("los")
            verb = "Te sobran" if plural else "Te sobra"
            if d < 0:
                verb = "Te faltan" if plural else "Te falta"
            move = "baja" if d > 0 else "sube"
            tip = (
                f"{verb} {noun}: {num(abs(d))} dB respecto de la referencia. "
                f"Antes de tocar el master, {move} {where}."
            )
        else:
            side, move = ("above", "turn down") if d > 0 else ("below", "bring up")
            tip = (
                f"{noun.capitalize()} {num(abs(d))} dB {side} the reference. "
                f"Before touching the master, {move} {where}."
            )
        t.number(f"band_{name}", x["db"], y["db"], lambda v: f"{signed(v)} dB")
        t.add(f"band_{name}", "Mezcla", label, f"{signed(x['db'])} dB", f"{signed(y['db'])} dB",
              _status(d, 1.5, 3.0), tip, weight=abs(d))  # fmt: skip
    return out


def _space(t: _Table, a: dict, b: dict) -> None:
    wa, wb = (dig(r, "sound", "stereo", "width") for r in (a, b))
    if wa is not None and wb is not None:
        d = wa - wb
        tip = (
            tr("Narrower than the reference: widen synths, percussion and reverbs; keep kick, bass and clap in the "
               "centre.",
               "Más angosto que la referencia: abre synths, percusión y reverbs; deja kick, bajo y clap al centro.")
            if d < 0
            else tr("Wider than the reference: check it in mono and make sure nothing important disappears.",
                    "Más ancho que la referencia: escúchalo en mono y revisa que no desaparezca nada importante.")
        )  # fmt: skip
        t.number("width", wa, wb, lambda v: f"{num(v * 100, 0)} %")
        t.add("width", "Mezcla", tr("Stereo width", "Ancho estéreo"), f"{num(wa * 100, 0)} %", f"{num(wb * 100, 0)} %",
              _status(d, 0.08, 0.18), tip, 0.9, abs(d) * 14)  # fmt: skip
    (ma, ca), (mb, cb) = (measured(r, "sound", "stereo", "sub_mono") for r in (a, b))
    if ma is not None and mb is not None:
        bad = mb and not ma
        yes, no = tr("yes", "sí"), "no"
        t.add("sub_mono", "Mezcla", tr("Mono sub", "Sub en mono"), yes if ma else no, yes if mb else no,
              "far" if bad else "match" if ma == mb else "info",
              tr("Put the sub in mono (Utility → Bass Mono at 120 Hz in Ableton): in a club a wide sub loses "
                 "power.",
                 "Pon el sub en mono (Utility → Bass Mono a 120 Hz en Ableton): en club el sub abierto pierde fuerza.")
              if bad else None, min(ca, cb), 6.0)  # fmt: skip
    (sa, ca), (sb, cb) = (measured(r, "sound", "sidechain", "detected") for r in (a, b))
    if sa is not None and sb is not None:
        da, db = (dig(r, "sound", "sidechain", "depth_db") for r in (a, b))

        def show(on: bool, r: dict) -> str:
            if not on:
                return tr("not detected", "no se detecta")
            sc = dig(r, "sound", "sidechain")
            return f"{num(sc['depth_db'])} dB, {num(sc['release_ms'], 0)} ms"

        status, tip = "info", None
        if sa and sb and da is not None and db is not None:
            status = _status(da - db, 2.0, 4.0)
            tip = (
                tr("Your pumping is {db} dB softer: lower the sidechain threshold.",
                   "Tu bombeo es {db} dB más suave: baja el threshold del sidechain.", db=num(abs(da - db)))
                if da > db
                else tr("Your pumping is {db} dB harder: raise the sidechain threshold.",
                        "Tu bombeo es {db} dB más fuerte: sube el threshold del sidechain.", db=num(abs(da - db)))
            )  # fmt: skip
        elif sb and not sa and db is not None:
            status = "far"
            target = dig(b, "sound", "sidechain", "target")
            tip = tr(
                "The reference pumps with the kick ({db} dB) and in your track it does not show: try a sidechain "
                "from the kick on {target}.",
                "La referencia bombea con el kick ({db} dB) y en tu tema no se nota: prueba un sidechain "
                "desde el kick en {target}.",
                db=num(db),
                target=stem(target) if target in STEMS_ES else tr("the bass", "el bajo"),
            )
        elif sb == sa:
            status = "match"
        t.add(
            "sidechain",
            "Mezcla",
            "Sidechain",
            show(sa, a),
            show(sb, b),
            status,
            tip,
            min(ca, cb),
            5.0,
        )
    ka, kb = (dig(r, "roles", "low_end", "kick_bass_overlap_db") for r in (a, b))
    conf = min(measured(r, "roles", "low_end", "sub_owner")[1] for r in (a, b))
    if ka is not None and kb is not None:
        worse = ka - kb
        t.number("kick_bass", ka, kb, lambda v: f"{num(v)} dB")
        t.add("kick_bass", "Mezcla", tr("Bass under the kick", "Bajo debajo del kick"), f"{num(ka)} dB",
              f"{num(kb)} dB", "far" if worse > 8 and ka > -10 else "match" if abs(worse) <= 8 else "info",
              tr("The bass masks the kick more than in the reference: deeper sidechain, bass notes off the hit "
                 "or a narrow cut at the kick's fundamental.",
                 "El bajo pisa al kick más que en la referencia: sidechain más profundo, notas del bajo fuera del "
                 "golpe o un corte angosto en la fundamental del kick."), conf, 7.0)  # fmt: skip


def _groove(t: _Table, a: dict, b: dict) -> None:
    (ba, ca), (bb, cb) = (measured(r, "tempo", "bpm") for r in (a, b))
    if ba is not None and bb is not None:
        t.number("bpm", ba, bb, lambda v: f"{num(v)} BPM")
        t.add("bpm", "Groove", "Tempo", f"{num(ba)} BPM", f"{num(bb)} BPM",
              "match" if abs(ba - bb) < 0.5 else "info", None, min(ca, cb))  # fmt: skip
    (pa, ca), (pb, cb) = (measured(r, "patterns", "best") for r in (a, b))
    if pa is not None and pb is not None:
        na, nb = (dig(r, "patterns", "best", "note") or p for r, p in ((a, pa), (b, pb)))
        t.add("pattern", "Groove", tr("Drum pattern", "Patrón de batería"), na, nb, "match" if pa == pb else "info",
              None, min(ca, cb))  # fmt: skip
    (sa, ca), (sb, cb) = (measured(r, "groove", "swing_16") for r in (a, b))
    if sa is not None and sb is not None:
        d = sa - sb
        tip = tr(
            "The reference has {more} swing on the 16ths ({b} % against {a} %). You can apply its groove to your "
            "MIDI from its page.",
            "La referencia lleva {more_es} swing en las semicorcheas ({b} % contra {a} %). Puedes aplicar su "
            "groove a tu MIDI desde su página.",
            more="more" if d < 0 else "less",
            more_es="más" if d < 0 else "menos",
            b=num(sb, 0),
            a=num(sa, 0),
        )
        t.number("swing", sa, sb, lambda v: f"{num(v)} %")
        t.add("swing", "Groove", tr("16th swing", "Swing de semicorcheas"), f"{num(sa)} %", f"{num(sb)} %",
              _status(d, 1.5, 3.0), tip, min(ca, cb), abs(d))  # fmt: skip
    for inst, name in (
        ("snare", "Clap / snare"),
        ("hihat", "Hats"),
        ("perc", tr("Percussion", "Percusión")),
    ):
        (oa, ca), (ob, cb) = (
            measured(r, "groove", "relative_offsets_ms", f"{inst}_vs_kick") for r in (a, b)
        )
        if oa is None or ob is None:
            continue
        d = oa - ob
        tip = (
            tr("To make it sit like the reference, move that channel {ms} ms earlier (Track Delay in Ableton).",
               "Para sentarlo como la referencia, adelanta ese canal {ms} ms (Track Delay en Ableton).",
               ms=num(abs(d), 0))
            if d > 0
            else tr("To make it sit like the reference, move that channel {ms} ms later (Track Delay in Ableton).",
                    "Para sentarlo como la referencia, atrasa ese canal {ms} ms (Track Delay en Ableton).",
                    ms=num(abs(d), 0))
        )  # fmt: skip
        t.number(f"offset_{inst}", oa, ob, lambda v: f"{signed(v)} ms")
        label = tr("{name} against the kick", "{name} contra el kick", name=name)
        t.add(f"offset_{inst}", "Groove", label, f"{signed(oa)} ms", f"{signed(ob)} ms",
              _status(d, 4.0, 9.0), tip, min(ca, cb), abs(d) * 0.4)  # fmt: skip


def _harmony(t: _Table, a: dict, b: dict) -> None:
    (ka, ca), (kb, cb) = (measured(r, "key", "key") for r in (a, b))
    if ka is None or kb is None:
        return
    cam_a, cam_b = dig(a, "key", "camelot"), dig(b, "key", "camelot")
    rel = camelot_relation(cam_a, cam_b)
    key = tr("Key", "Tonalidad")
    t.add("key", "Armonía", f"{key} ({rel})" if rel else key, f"{key_name(ka)} ({cam_a})",
          f"{key_name(kb)} ({cam_b})", "match" if ka == kb else "info", None, min(ca, cb))  # fmt: skip
    (ma, ca), (mb, cb) = (measured(r, "bassline", "movement") for r in (a, b))
    if ma is not None and mb is not None:
        es = {
            "pedal": "pedal",
            "riff": "riff",
            "walking": "walking",
            "melodic": tr("melodic", "melódico"),
        }
        t.add("bass_movement", "Armonía", tr("Bass movement", "Movimiento del bajo"), es.get(ma, ma), es.get(mb, mb),
              "match" if ma == mb else "info", None, min(ca, cb))  # fmt: skip


def _first(sections: list[dict], label: str) -> dict | None:
    return next((s for s in sections if s["label"] == label), None)


def _arrangement(t: _Table, a: dict, b: dict) -> list[str]:
    sa, sb = (dig(r, "arrangement", "sections") or [] for r in (a, b))
    if not sa or not sb:
        return []
    out = []
    na, nb = sa[-1]["end_bar"], sb[-1]["end_bar"]
    t.number("total_bars", na, nb, lambda v: bars(round(v)))
    t.add("total_bars", "Arreglo", tr("Length", "Duración"), bars(na), bars(nb),
          "match" if abs(na - nb) <= 8 else "info")  # fmt: skip
    hook = next((lb for lb in ("drop", "chorus") if _first(sa, lb) and _first(sb, lb)), None)
    if hook:
        what = {"drop": "drop", "chorus": tr("chorus", "estribillo")}[hook]
        fa, fb = _first(sa, hook), _first(sb, hook)
        conf = min(fa["confidence"], fb["confidence"])
        d = fa["start_bar"] - fb["start_bar"]
        tip = (
            tr("Your first {what} comes {bars} later than in the reference: shorten what comes before if you "
               "want the same tension.",
               "Tu primer {what} llega {bars} después que en la referencia: acorta lo que hay antes si buscas la "
               "misma tensión.", what=what, bars=bars(abs(d)))
            if d > 0
            else tr("Your first {what} comes {bars} earlier than in the reference: lengthen what comes before if "
                    "you want the same tension.",
                    "Tu primer {what} llega {bars} antes que en la referencia: alarga lo que hay antes si buscas la "
                    "misma tensión.", what=what, bars=bars(abs(d)))
        )  # fmt: skip

        def bar(v: float) -> str:
            return tr("bar {n}", "compás {n}", n=round(v) + 1)

        t.number("first_hook", fa["start_bar"], fb["start_bar"], bar)
        t.add("first_hook", "Arreglo", tr("First {what}", "Primer {what}", what=what), bar(fa["start_bar"]),
              bar(fb["start_bar"]), _status(d, 4, 16), tip, conf, min(abs(d) / 8, 5))  # fmt: skip
        ca, cb = (sum(s["label"] == hook for s in x) for x in (sa, sb))
        t.add("hooks", "Arreglo", tr("Number of {what}s", "Cantidad de {what}s", what=what), str(ca), str(cb),
              "match" if ca == cb else "info", None, conf)  # fmt: skip
        xa, xb = (_lift(x, hook) for x in (sa, sb))
        if xa is not None and xb is not None:
            d = xa - xb
            tip = tr(
                "From what comes before into the {what} the reference lifts the energy more: empty the end of the "
                "build (no kick or lows in the last bar) so it hits harder.",
                "Entre lo que hay antes y el {what} la referencia sube más la energía: vacía el final del build "
                "(sin kick ni graves el último compás) para que entre con más fuerza.",
                what=what,
            )
            t.add("lift", "Arreglo", tr("Energy jump into the {what}", "Salto de energía al entrar el {what}",
                                        what=what), f"{signed(xa * 100, 0)} pts",
                  f"{signed(xb * 100, 0)} pts", "far" if d < -0.15 else "match" if abs(d) <= 0.08 else "close",
                  tip if d < 0 else None, conf, 4.0)  # fmt: skip
    for r, sec, who in (
        (a, sa, tr("Your track", "Tu tema")),
        (b, sb, tr("The reference", "La referencia")),
    ):
        parts = " · ".join(f"{s['name']} ({s['end_bar'] - s['start_bar']})" for s in sec)
        bpm = num(measured(r, "tempo", "bpm")[0] or 0)
        out.append(tr("{who} ({bpm} BPM), in bars: {parts}.", "{who} ({bpm} BPM), en compases: {parts}.",
                      who=who, bpm=bpm, parts=parts))  # fmt: skip
    return out


def _lift(sections: list[dict], label: str) -> float | None:
    """Mean energy step from the previous section into each section with this label."""
    steps = [
        s["energy"] - p["energy"]
        for p, s in zip(sections, sections[1:], strict=False)
        if s["label"] == label
    ]
    return sum(steps) / len(steps) if steps else None


def _roles(t: _Table, a: dict, b: dict) -> None:
    (pa, ca), (pb, cb) = (measured(r, "roles", "protagonist") for r in (a, b))
    if pa is not None and pb is not None:
        t.add("protagonist", "Roles", tr("Lead element", "Protagonista"), stem(pa), stem(pb),
              "match" if pa == pb else "info", None, min(ca, cb))  # fmt: skip
    sa, sb = ({s["stem"]: s["share"] for s in dig(r, "roles", "stems") or []} for r in (a, b))
    for key in ("drums", "bass", "vocals", "other"):
        if key not in sa or key not in sb or max(sa[key], sb[key]) < 0.05:
            continue
        d = sa[key] - sb[key]
        name = stem(key)
        tip = (
            tr("{Name}: heavier in your mix than in the reference. Turn that group down 1 dB at a time with the "
               "volume matched.",
               "{Name}: pesa más en tu mezcla que en la referencia. Baja ese grupo de a 1 dB con el volumen "
               "igualado.", Name=name.capitalize())
            if d > 0
            else tr("{Name}: lighter in your mix than in the reference. Bring that group up 1 dB at a time with "
                    "the volume matched.",
                    "{Name}: pesa menos en tu mezcla que en la referencia. Sube ese grupo de a 1 dB con el volumen "
                    "igualado.", Name=name.capitalize())
        )  # fmt: skip
        t.number(f"share_{key}", sa[key], sb[key], lambda v: f"{num(v * 100, 0)} %")
        t.add(f"share_{key}", "Roles", tr("Weight in the mix: {name}", "Peso en la mezcla: {name}", name=name),
              f"{num(sa[key] * 100, 0)} %", f"{num(sb[key] * 100, 0)} %", _status(d, 0.06, 0.12), tip,
              min(ca, cb, 0.75), abs(d) * 25)  # fmt: skip
