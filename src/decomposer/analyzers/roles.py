"""RoleMap: who carries the track, section by section, and who owns the sub.

- Share per stem per bar: K-weighted power of each stem, normalized so the four shares sum to 1.
- Protagonist: in club music the drums take most of the energy because they are the rhythm bed, not
  the hook. The protagonist is the loudest non-drum stem (vocals get priority when they sound often
  and are not much quieter than the best non-drum stem); the drums only win when nothing else is
  really there (a drum tool). `summary` states the drum share so the choice is explicit.
- Low end: sub (< 60 Hz) energy of the kick (drum stem, at kick hits) against the bass (bass stem,
  everywhere), and how much bass sits in the kick's fundamental band while the kick sounds.

Contract: docs/api.md §2 (`roles`).
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from decomposer import i18n
from decomposer.analyzers.arrangement import (
    STEMS,
    ArrangementReport,
    bar_edges,
    db,
    spectral_bars,
    stem_name,
)
from decomposer.analyzers.drums import DrumHits
from decomposer.analyzers.grid import Grid
from decomposer.analyzers.separation import Stems
from decomposer.core.graph import (
    AnalysisContext,
    Analyzer,
    AnalyzerConfig,
    AnalyzerSkipped,
    register,
)
from decomposer.core.measure import Measured, clamp01, count_confidence

Stem = Literal["drums", "bass", "vocals", "other"]
SubOwner = Literal["kick", "bass", "shared"]
NON_DRUM: tuple[str, ...] = ("bass", "vocals", "other")
# (who, verb) in English and in Spanish.
LEAD_PHRASES: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "bass": (("the bass", "leads"), ("el bajo", "manda")),
    "vocals": (("the vocals", "lead"), ("las voces", "mandan")),
    "other": (
        ("the synths and other instruments (“other” stem)", "lead"),
        ("los sintes y demás instrumentos (stem «otros»)", "mandan"),
    ),
    "drums": (("the drums", "lead"), ("la batería", "manda")),
}
# StemRole.character is a value the UI and tests compare (it stays in Spanish); this is how it reads.
CHARACTER_NAMES: dict[str, tuple[str, str]] = {
    "protagonista": ("lead", "protagonista"),
    "acompañamiento": ("accompaniment", "acompañamiento"),
    "textura": ("texture", "textura"),
    "ausente": ("absent", "ausente"),
}


class ShareItem(BaseModel):
    stem: Stem
    share: float


class SectionRoles(BaseModel):
    section_index: int
    lead: Stem
    ranking: list[ShareItem]


class LowEnd(BaseModel):
    sub_owner: Measured[SubOwner]
    kick_bass_overlap_db: float


class StemRole(BaseModel):
    stem: Stem
    share: float
    presence: float
    character: str  # "protagonista" | "acompañamiento" | "textura" | "ausente"


class RolesReport(BaseModel):
    protagonist: Measured[Stem]
    stems: list[StemRole]
    by_section: list[SectionRoles]
    by_bar: dict[str, list[float]]
    low_end: LowEnd
    summary: list[str]


class RolesConfig(AnalyzerConfig):
    n_fft: int = 2048
    hop: int = 1024
    # Drums are the protagonist only when the best non-drum stem stays under this share.
    drum_tool_max_other_share: float = 0.05
    # Vocals lead when present in this fraction of bars and at least this fraction of the best
    # non-drum share: the ear follows a voice before a louder pad.
    vocal_presence: float = 0.35
    vocal_relative_share: float = 0.5
    sub_hz: float = 60.0
    sub_shared_db: float = 3.0  # |bass - kick| sub energy within this is "shared"
    kick_window_s: float = 0.12
    accompaniment_share: float = 0.1
    presence_activity: float = 0.3


def _lead(shares: dict[str, float], presence: dict[str, float], cfg: RolesConfig) -> str:
    nd = sorted(NON_DRUM, key=lambda s: shares[s], reverse=True)
    best = nd[0]
    if shares[best] < cfg.drum_tool_max_other_share and shares["drums"] > shares[best]:
        return "drums"
    v = shares["vocals"]
    if (
        best != "vocals"
        and presence.get("vocals", 0.0) >= cfg.vocal_presence
        and v >= cfg.vocal_relative_share * shares[best]
    ):
        return "vocals"
    return best


def _sub_energy(x: np.ndarray, sr: int, hz: float) -> tuple[np.ndarray, float]:
    """Squared sub-band signal (zero-phase low-pass), decimated to ~1 kHz for cheap windowing."""
    from scipy.signal import butter, sosfiltfilt

    sos = butter(4, hz, btype="lowpass", fs=sr, output="sos")
    step = max(1, sr // 1000)
    y = sosfiltfilt(sos, x)[::step]
    return y * y, sr / step


def _band_energy_at(x: np.ndarray, sr: int, times: np.ndarray, win_s: float, lo: float, hi: float):
    """Mean power spectrum of windows starting at `times`, and the bin frequencies."""
    n = int(2 ** np.ceil(np.log2(max(64, win_s * sr))))
    idx = (np.asarray(times) * sr).astype(int)
    idx = idx[(idx >= 0) & (idx + n <= len(x))]
    if len(idx) == 0:
        return None, None
    w = np.hanning(n)
    frames = np.stack([x[i : i + n] * w for i in idx])
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(n, 1 / sr)
    sel = (freqs >= lo) & (freqs <= hi)
    return spec[:, sel].mean(axis=0), freqs[sel]


def measure_low_end(
    drums: np.ndarray,
    bass: np.ndarray,
    sr: int,
    kick_times: np.ndarray,
    active: np.ndarray,
    cfg: RolesConfig,
    quality: float,
) -> tuple[LowEnd, float | None]:
    """(LowEnd, kick fundamental in Hz). `active` selects the kicks to measure (where bass plays)."""
    kt = np.asarray(kick_times, dtype=float)
    kt_meas = kt[active] if active.sum() >= 16 else kt
    if len(kt_meas) < 8:
        return (
            LowEnd(
                sub_owner=Measured(
                    value="shared",
                    confidence=0.0,
                    note=i18n.pick("not enough kicks", "sin kicks suficientes"),
                ),
                kick_bass_overlap_db=0.0,
            ),
            None,
        )
    rng = np.random.default_rng(0)
    if len(kt_meas) > 400:
        kt_meas = np.sort(rng.choice(kt_meas, 400, replace=False))

    # Sub ownership: kick sub energy (drum stem inside kick windows) vs bass sub energy over the same
    # stretch of the track (from the first to the last measured kick).
    ed, fs = _sub_energy(drums, sr, cfg.sub_hz)
    eb, _ = _sub_energy(bass, sr, cfg.sub_hz)
    w = int(cfg.kick_window_s * fs)
    mask = np.zeros(len(ed), dtype=bool)
    for t in kt:
        i = int(t * fs)
        mask[max(0, i) : min(len(ed), i + w)] = True
    a, b = int(kt_meas[0] * fs), min(len(ed), int(kt_meas[-1] * fs) + w)
    e_kick = float(ed[a:b][mask[a:b]].sum())
    e_bass = float(eb[a:b].sum())
    r_db = float(db(e_bass) - db(e_kick))
    if abs(r_db) <= cfg.sub_shared_db:
        owner: SubOwner = "shared"
        margin = 1.0 - abs(r_db) / cfg.sub_shared_db
    else:
        owner = "bass" if r_db > 0 else "kick"
        margin = clamp01((abs(r_db) - cfg.sub_shared_db) / 6.0)
    conf = clamp01(quality * count_confidence(len(kt_meas), 32) * (0.55 + 0.45 * margin))

    # Overlap: bass vs kick energy in the kick's fundamental band (±1/3 octave) during kick hits.
    spec_k, freqs = _band_energy_at(drums, sr, kt_meas, 0.1, 30.0, 150.0)
    spec_b, _ = _band_energy_at(bass, sr, kt_meas, 0.1, 30.0, 150.0)
    f0 = None
    overlap = 0.0
    if spec_k is not None and spec_b is not None and freqs is not None:
        f0 = float(freqs[int(np.argmax(spec_k))])
        band = (freqs >= f0 / 2 ** (1 / 3)) & (freqs <= f0 * 2 ** (1 / 3))
        overlap = float(db(spec_b[band].sum()) - db(spec_k[band].sum()))
    return (
        LowEnd(
            sub_owner=Measured(
                value=owner,
                confidence=round(conf, 3),
                unit=None,
                note=i18n.t(
                    "bass − kick below {hz:.0f} Hz: {r:+.1f} dB",
                    "bajo − kick bajo {hz:.0f} Hz: {r:+.1f} dB",
                    hz=cfg.sub_hz,
                    r=r_db,
                ),
            ),
            kick_bass_overlap_db=round(max(-60.0, min(60.0, overlap)), 1),
        ),
        f0,
    )


def bass_movement(bass: np.ndarray, sr: int, active_times: tuple[float, float]) -> int:
    """Number of pitch classes that each hold >= 8% of the voiced bass frames (1 = pedal)."""
    from scipy.signal import decimate

    a, b = (int(t * sr) for t in active_times)
    x = bass[a:b]
    q = max(1, sr // 5512)
    if q > 1:
        x = decimate(x, q, ftype="fir", zero_phase=True)
    fs = sr / q
    n_fft, hop = 2048, 1024
    if len(x) < n_fft * 4:
        return 0
    frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop] * np.hanning(n_fft)
    spec = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(n_fft, 1 / fs)
    sel = (freqs >= 30) & (freqs <= 250)
    s = spec[:, sel]
    e = s.sum(axis=1)
    voiced = e > 0.2 * np.percentile(e, 90)
    if voiced.sum() < 16:
        return 0
    f = freqs[sel][np.argmax(s[voiced], axis=1)]
    pc = np.round(12 * np.log2(f / 440.0)).astype(int) % 12
    frac = np.bincount(pc, minlength=12) / len(pc)
    return int(np.sum(frac >= 0.08))


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def _hedge(c: float) -> str | None:
    if c >= 0.8:
        return ""
    if c >= 0.5:
        return i18n.pick("probably ", "probablemente ")
    return None


def analyze_roles(
    stems: Stems,
    grid: Grid,
    arrangement: ArrangementReport,
    hits: DrumHits,
    duration: float,
    cfg: RolesConfig | None = None,
) -> RolesReport:
    cfg = cfg or RolesConfig()
    if stems.is_drum_only_input or stems.get("drums") is None:
        raise AnalyzerSkipped(
            "only a drum stem: no roles to share out",
            "solo hay stem de batería: no hay roles que repartir",
        )
    edges = bar_edges(grid, duration)
    n = len(edges) - 1
    if n != len(arrangement.bars):
        n = min(n, len(arrangement.bars))
        edges = edges[: n + 1]
    present = [s for s in STEMS if stems.get(s) is not None]

    power = {s: np.zeros(n) for s in STEMS}
    for s in present:
        a = stems.get(s)
        assert a is not None
        power[s] = spectral_bars(a.mono(), a.sr, edges, cfg.n_fft, cfg.hop).kpow[:n]
    total = sum(power.values()) + 1e-12
    by_bar = {s: power[s] / total for s in STEMS}
    grand = float(sum(p.sum() for p in power.values())) + 1e-12
    shares = {s: float(power[s].sum() / grand) for s in STEMS}
    presence = {
        s: float(np.mean([getattr(b.layers, s) >= cfg.presence_activity for b in arrangement.bars]))
        for s in STEMS
    }

    protagonist = _lead(shares, presence, cfg)

    by_section: list[SectionRoles] = []
    agree = 0.0
    total_len = 0
    for sec in arrangement.sections:
        a, b = sec.start_bar, min(sec.end_bar, n)
        if b <= a:
            continue
        sp = {s: float(power[s][a:b].sum()) for s in STEMS}
        tot = sum(sp.values()) + 1e-12
        ss = {s: sp[s] / tot for s in STEMS}
        pres = {
            s: float(
                np.mean(
                    [getattr(x.layers, s) >= cfg.presence_activity for x in arrangement.bars[a:b]]
                )
            )
            for s in STEMS
        }
        lead = _lead(ss, pres, cfg)
        ranking = sorted(STEMS, key=lambda s: ss[s], reverse=True)
        by_section.append(
            SectionRoles(
                section_index=sec.index,
                lead=lead,  # type: ignore[arg-type]
                ranking=[ShareItem(stem=s, share=round(ss[s], 3)) for s in ranking],  # type: ignore[arg-type]
            )
        )
        # Consistency counts only sections where something besides the drums plays.
        if max(ss[s] for s in NON_DRUM) >= cfg.drum_tool_max_other_share:
            total_len += b - a
            agree += (b - a) * (lead == protagonist)
    consistency = agree / total_len if total_len else 0.0

    if protagonist == "drums":
        nd = max(shares[s] for s in NON_DRUM)
        margin = clamp01((shares["drums"] - nd) / max(shares["drums"], 1e-9))
    else:
        others = sorted((shares[s] for s in NON_DRUM if s != protagonist), reverse=True)
        second = others[0] if others else 0.0
        margin = clamp01((shares[protagonist] - second) / max(shares[protagonist], 1e-9))
    q = stems.quality / 0.85 if stems.quality < 0.85 else 1.0
    q = clamp01(q * (0.85 if "vocals" not in present else 1.0))
    p_conf = clamp01(q * (0.3 + 0.35 * consistency + 0.35 * clamp01(margin / 0.5)))

    # Low end, where kick and bass play together.
    kick_t = hits.get("kick").times
    drums_a, bass_a = stems.get("drums"), stems.get("bass")
    low = LowEnd(
        sub_owner=Measured(
            value="kick", confidence=0.0, note=i18n.pick("no bass stem", "sin stem de bajo")
        ),
        kick_bass_overlap_db=0.0,
    )
    f0 = None
    moves = 0
    if bass_a is not None and drums_a is not None and len(kick_t):
        bass_bars = np.array([b.layers.bass >= 0.5 for b in arrangement.bars[:n]])
        kb = np.searchsorted(edges, kick_t, side="right") - 1
        ok = (kb >= 0) & (kb < n)
        active = np.zeros(len(kick_t), dtype=bool)
        active[ok] = bass_bars[kb[ok]]
        # HPSS puts the kick's sustained sub in the harmonic part, i.e. in its "bass" stem: the low
        # end is only trustworthy with a neural separation.
        low_q = stems.quality if stems.backend != "hpss" else 0.3
        low, f0 = measure_low_end(
            drums_a.mono(), bass_a.mono(), drums_a.sr, kick_t, active, cfg, low_q
        )
        if bass_bars.any():
            i = np.nonzero(bass_bars)[0]
            moves = bass_movement(bass_a.mono(), bass_a.sr, (edges[i[0]], edges[i[-1] + 1]))

    stem_roles = []
    for s in STEMS:
        if s not in present or presence[s] < 0.1 or shares[s] < 0.01:
            ch = "ausente"
        elif s == protagonist:
            ch = "protagonista"
        elif shares[s] >= cfg.accompaniment_share or s == "drums":
            ch = "acompañamiento"
        else:
            ch = "textura"
        stem_roles.append(
            StemRole(
                stem=s, share=round(shares[s], 3), presence=round(presence[s], 3), character=ch
            )  # type: ignore[arg-type]
        )

    summary = _summary(shares, presence, protagonist, p_conf, low, f0, moves, present)
    return RolesReport(
        protagonist=Measured(
            value=protagonist,  # type: ignore[arg-type]
            confidence=round(p_conf, 3),
            note=i18n.t(
                "margin {m:.2f}, consistent in {pct} of the bars",
                "margen {m:.2f}, consistente en {pct} de los compases",
                m=margin,
                pct=_pct(consistency),
            ),
        ),
        stems=stem_roles,
        by_section=by_section,
        by_bar={s: [round(float(v), 3) for v in by_bar[s]] for s in STEMS},
        low_end=low,
        summary=summary,
    )


def _summary(
    shares: dict[str, float],
    presence: dict[str, float],
    protagonist: str,
    conf: float,
    low: LowEnd,
    f0: float | None,
    moves: int,
    present: list[str],
) -> list[str]:
    out = []
    d = shares["drums"]
    if d >= 0.4:
        out.append(
            i18n.t(
                "The drums carry {pct} of the perceived energy: they are the rhythmic base, as usual "
                "in club music, so the lead is measured among the other elements.",
                "La batería concentra el {pct} de la energía percibida: es la base rítmica, lo normal "
                "en música de club, así que el protagonismo se mide entre los demás elementos.",
                pct=_pct(d),
            )
        )
    h = _hedge(conf)
    if h is None:
        out.append(
            i18n.pick(
                "No clear lead: the elements share the weight.",
                "No hay un protagonista claro: los elementos se reparten el peso.",
            )
        )
    elif protagonist == "drums":
        out.append(
            i18n.t(
                "This is {h}a drum track: the other elements barely weigh in.",
                "{H}es un tema de batería: los demás elementos casi no pesan.",
                h=h,
                H=h.capitalize(),
            ).strip()
        )
    else:
        (who_en, verb_en), (who_es, verb_es) = LEAD_PHRASES[protagonist]
        outside = shares["drums"] > shares[protagonist]
        pre = i18n.pick("Outside the drums, ", "Fuera de la batería, ") if outside else ""
        line = i18n.t(
            "{pre}{who} {h}{verb} ({pct} of the energy).",
            "{pre}{h}{who} {verb} ({pct} de la energía).",
            pre=pre,
            h=h,
            who=i18n.pick(who_en, who_es),
            verb=i18n.pick(verb_en, verb_es),
            pct=_pct(shares[protagonist]),
        )
        out.append(line[0].upper() + line[1:])
    if protagonist == "bass" and h is not None:
        nd = sum(shares[s] for s in NON_DRUM)
        dominant = nd > 0 and shares["bass"] / nd >= 0.6
        if moves >= 3:
            what = (
                i18n.t("a {n}-note riff", "un riff de {n} notas", n=moves)
                if moves <= 4
                else i18n.t("a {n}-note line", "una línea de {n} notas", n=moves)
            )
            tail = (
                i18n.pick(": the bass is the clear lead", ": el bajo es full protagonista")
                if dominant
                else ""
            )
            out.append(
                i18n.t(
                    "The bass plays {what}, carrying the track's melodic movement{tail}.",
                    "El bajo lleva {what}, con el movimiento melódico del tema{tail}.",
                    what=what,
                    tail=tail,
                )
            )
        elif moves:
            out.append(
                i18n.pick(
                    "The bass barely changes note: it leads through weight and groove more than "
                    "melody.",
                    "El bajo casi no cambia de nota: manda por peso y groove más que por melodía.",
                )
            )
    lh = _hedge(low.sub_owner.confidence)
    if lh is not None:
        owner = low.sub_owner.value
        if i18n.current() == "es":
            who = {
                "kick": "manda el kick",
                "bass": "manda el bajo",
                "shared": "kick y bajo se reparten la energía",
            }[owner]
            line = f"En el sub (< 60 Hz) {lh}{who}."
        else:
            who, verb = {
                "kick": ("the kick", "dominates"),
                "bass": ("the bass", "dominates"),
                "shared": ("kick and bass", "share the energy"),
            }[owner]
            line = f"In the sub (< 60 Hz) {who} {lh}{verb}."
        ov = low.kick_bass_overlap_db
        if f0:
            line += i18n.t(
                " At the kick's fundamental (~{f0:.0f} Hz) ",
                " En la fundamental del kick (~{f0:.0f} Hz) ",
                f0=f0,
            )
            if ov <= -12:
                line += i18n.t(
                    "the bass sits {db:.0f} dB below while the kick sounds: they do not clash "
                    "(sidechain, offbeat bass or a cut in that band).",
                    "el bajo queda {db:.0f} dB por debajo mientras suena el kick: no se pisan "
                    "(sidechain, bajo en contratiempo o un corte en esa banda).",
                    db=abs(ov),
                )
            elif ov <= -3:
                line += i18n.t(
                    "the bass sits {db:.0f} dB below the kick: they barely overlap.",
                    "el bajo queda {db:.0f} dB por debajo del kick: se pisan poco.",
                    db=abs(ov),
                )
            else:
                line += i18n.t(
                    "the bass reaches {ov:+.0f} dB against the kick: they overlap, a possible "
                    "clash in the sub.",
                    "el bajo llega a {ov:+.0f} dB del kick: se pisan, posible choque en el sub.",
                    ov=ov,
                )
        out.append(line)
    if "vocals" not in present:
        out.append(
            i18n.pick(
                "DSP separation (no Demucs): there is no vocal stem and part of the kick lands in "
                "the bass stem, so the split is approximate.",
                "Separación DSP (sin Demucs): no hay stem de voces y parte del kick cae en el stem de "
                "bajo, así que el reparto es aproximado.",
            )
        )
    elif protagonist != "vocals" and presence["vocals"] >= 0.15 and shares["vocals"] >= 0.02:
        out.append(
            i18n.t(
                "The vocals appear in {pct} of the bars, as texture or a hook.",
                "Las voces aparecen en el {pct} de los compases, como textura o gancho.",
                pct=_pct(presence["vocals"]),
            )
        )
    return out[:5]


@register
class RoleMap(Analyzer):
    name = "roles"
    version = "0.1.0"
    requires = ("separation", "grid", "voices", "arrangement")
    config_model = RolesConfig
    localized = True  # summary and notes

    def run(self, ctx: AnalysisContext, inputs: dict[str, Any]) -> RolesReport:
        return analyze_roles(
            inputs["separation"],
            inputs["grid"],
            inputs["arrangement"],
            inputs["voices"],
            ctx.audio.duration,
            self.config,  # type: ignore[arg-type]
        )


def render_markdown_roles(r: RolesReport) -> list[str]:
    lines = [i18n.pick("## Roles in the mix", "## Roles en la mezcla"), ""]
    lines += [f"- {s}" for s in r.summary]
    header = i18n.pick("| Stem | Weight | Presence | Role |", "| Stem | Peso | Presencia | Rol |")
    lines += ["", header, "|---|---|---|---|"]
    for s in sorted(r.stems, key=lambda x: x.share, reverse=True):
        role = i18n.pick(*CHARACTER_NAMES.get(s.character, (s.character, s.character)))
        lines.append(f"| {stem_name(s.stem)} | {_pct(s.share)} | {_pct(s.presence)} | {role} |")
    lines += [
        "",
        i18n.t(
            "Sub (< 60 Hz): {owner} (confidence {c:.2f}); bass vs kick at the kick's fundamental: "
            "{ov:+.1f} dB.",
            "Sub (< 60 Hz): {owner} (confianza {c:.2f}); bajo vs kick en la fundamental del kick: "
            "{ov:+.1f} dB.",
            owner=r.low_end.sub_owner.value,
            c=r.low_end.sub_owner.confidence,
            ov=r.low_end.kick_bass_overlap_db,
        ),
        "",
    ]
    return lines
