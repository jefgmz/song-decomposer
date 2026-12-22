import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { SongReport } from "../../api/types";
import { STEMS } from "../../api/types";
import { noteName, num, pct, pctValue, time } from "../../lib/format";
import { tier } from "../../lib/confidence";
import { INSTRUMENT_NAME, MOVEMENT_NAME, SECTION_COLOR, STEM_COLOR, STEM_NAME, TIMING_NAME } from "../../lib/vocab";
import { NotesPanel } from "../analysis/NotesPanel";
import { TrustNote } from "../reliability/TrustNote";
import { hedged } from "../analysis/shared";
import { Icon } from "../common/Icon";
import { t } from "../../i18n";

export type SummaryLink = "arreglo" | "groove" | "mezcla" | "bajo";

interface Row {
  tab: SummaryLink;
  link: string;
  picture: ReactNode;
  statement: string;
  detail: ReactNode;
}

const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const list = (parts: string[]) => (parts.length < 2 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")}${t("common.and")}${parts[parts.length - 1]}`);

/** What a producer would say after listening once, each line with the way to its detail. */
export function SummaryTab({ report, jobId, onOpen }: { report: SongReport; jobId: string; onOpen: (tab: SummaryLink) => void }) {
  const rows = [arrangementRow(report), grooveRow(report), roleRow(report), bassRow(report), soundRow(report)].filter((r): r is Row => r !== null);
  return (
    <>
      <TrustNote report={report} />
      <ul className="gist">
        {rows.map((r) => (
          <li key={r.tab + r.link} className="gist__row">
            <div className="gist__picture" aria-hidden="true">
              {r.picture}
            </div>
            <div className="gist__text">
              <h2 className="gist__statement">{r.statement}</h2>
              <p className="gist__detail">{r.detail}</p>
            </div>
            <Link
              to={`/tema/${jobId}/${r.tab}`}
              className="gist__link"
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey) return; // a new tab or window: the browser's job
                e.preventDefault();
                onOpen(r.tab);
              }}
            >
              {r.link} <Icon name="forward" size={15} />
            </Link>
          </li>
        ))}
      </ul>
      <details className="fineprint">
        <summary>{t("summary.fineprint")}</summary>
        <NotesPanel report={report} />
      </details>
    </>
  );
}

function arrangementRow({ arrangement: a }: SongReport): Row | null {
  if (!a?.sections.length) return null;
  const peak = a.sections.find((s) => s.label === "drop" || s.label === "chorus");
  const bars = a.sections[a.sections.length - 1].end_bar || 1;
  return {
    tab: "arreglo",
    link: t("summary.seeArrangement"),
    statement: peak
      ? hedged(peak.confidence, t(peak.label === "drop" ? "summary.firstDrop" : "summary.firstChorus", { bar: peak.start_bar + 1, time: time(peak.start_s) }))
      : t("summary.sections", { n: a.sections.length, bars }),
    detail: t("summary.inBars", { list: a.sections.map((s) => `${s.name} (${s.end_bar - s.start_bar})`).join(", ") }),
    picture: (
      <div className="pic-sections">
        {a.sections.map((s) => (
          <span key={s.index} style={{ flexGrow: s.end_bar - s.start_bar, height: `${30 + 70 * s.energy}%`, background: SECTION_COLOR[s.label] }} />
        ))}
      </div>
    ),
  };
}

function grooveRow({ groove, patterns }: SongReport): Row | null {
  const label = patterns?.best ? patterns.matches[0]?.label : null;
  if (!groove && !patterns) return null;
  // One figure per instrument when they really differ: the average would describe none of them.
  const own = (groove?.instruments ?? []).filter((i) => i.instrument !== "kick" && i.swing_16 && tier(i.swing_16.confidence) !== "low");
  const values = own.map((i) => i.swing_16!.value);
  const differ = values.length > 1 && Math.max(...values) - Math.min(...values) >= 3;
  const swing = differ
    ? t("summary.swingEach", {
        list: list(own.map((i) => t("summary.swingOf", { inst: lower(INSTRUMENT_NAME[i.instrument] ?? i.instrument), value: pctValue(i.swing_16!.value, 0) }))),
      })
    : groove?.swing_16
      ? t("summary.swing16", { value: pctValue(groove.swing_16.value, 0) })
      : null;
  const timing = groove ? (TIMING_NAME[groove.timing_style.value] ?? groove.timing_style.value) : null;
  const steps = patterns?.dominant ?? {};
  return {
    tab: "groove",
    link: t("summary.seeGroove"),
    statement: label && patterns?.best ? hedged(patterns.best.confidence, label) : patterns?.description || t("summary.noPattern"),
    detail: `${[label ? patterns?.description : null, [swing, timing && (swing ? lower(timing) : timing)].filter(Boolean).join(", ")].filter(Boolean).join(". ")}.`,
    picture: (
      <div className="pic-steps">
        {["hihat", "perc", "snare", "kick"]
          .filter((k) => steps[k])
          .map((k) => (
            <div key={k} style={{ ["--cell" as string]: `var(--drum-${k})`, ["--steps" as string]: String(steps[k].length) }}>
              {steps[k].map((v, i) => (
                <span key={i} style={{ opacity: v < 0.12 ? 0.12 : 0.25 + 0.75 * v }} className={v < 0.12 ? "off" : undefined} />
              ))}
            </div>
          ))}
      </div>
    ),
  };
}

function roleRow({ roles }: SongReport): Row | null {
  if (!roles) return null;
  const lead = roles.protagonist;
  return {
    tab: "mezcla",
    link: t("summary.seeMix"),
    statement: hedged(lead.confidence, t(`summary.lead.${lead.value}`)),
    detail: t("summary.energy", { list: roles.stems.map((s) => `${STEM_NAME[s.stem]} ${pct(s.share)}`).join(", ") }),
    picture: (
      <div className="pic-shares">
        {STEMS.map((s) => {
          const share = roles.stems.find((r) => r.stem === s)?.share ?? 0;
          return share > 0.005 ? <span key={s} style={{ flexGrow: share, background: STEM_COLOR[s] }} /> : null;
        })}
      </div>
    ),
  };
}

function bassRow({ bassline: b }: SongReport): Row | null {
  if (!b?.notes) return null;
  const notes = Object.entries(b.root_histogram).sort((x, y) => y[1] - x[1]);
  const main = notes.filter(([, v]) => v >= 0.08).slice(0, 4);
  const top = notes[0]?.[1] || 1;
  return {
    tab: "bajo",
    link: t("summary.seeBass"),
    statement: hedged(b.movement.confidence, t("summary.bassline", { movement: lower(MOVEMENT_NAME[b.movement.value] ?? b.movement.value) })),
    detail: t("summary.bassRange", { lo: noteName(b.range[0]), hi: noteName(b.range[1]), notes: list(main.map(([n]) => noteName(n))) }),
    picture: (
      <div className="pic-notes">
        {main.map(([n, v]) => (
          <span key={n} style={{ height: `${Math.max(12, (v / top) * 100)}%` }}>
            <b>{noteName(n)}</b>
          </span>
        ))}
      </div>
    ),
  };
}

function soundRow({ sound }: SongReport): Row | null {
  if (!sound) return null;
  const value = (key: string) => sound.attributes.find((a) => a.key === key && tier(a.confidence) !== "low")?.value;
  // Attribute keys are the backend's ids (the same in every language); their values come translated.
  const tone = value("brillo");
  const width = value("ancho");
  const bands = sound.spectral_balance.bands;
  const sc = sound.sidechain;
  const pump = sc.detected.value && sc.target && sc.depth_db != null
    ? hedged(sc.detected.confidence, t(`summary.pump.${sc.target}`, { db: num(Math.abs(sc.depth_db), 0) }))
    : t("summary.noPump");
  const range = Math.max(6, ...bands.map((b) => Math.abs(b.db)));
  return {
    tab: "mezcla",
    link: t("summary.seeSound"),
    statement: capital([tone && t("summary.tone", { value: tone }), width && t("summary.stereo", { value: width })].filter(Boolean).join(", ")) || t("summary.soundFallback"),
    detail: `${pump}. ${sound.stereo.sub_mono.value ? t("summary.subMono") : t("summary.subNotMono")}.`,
    picture: (
      <div className="pic-bands">
        {bands.map((b) => (
          <span key={b.name} style={{ height: `${50 + (b.db / range) * 45}%` }} />
        ))}
      </div>
    ),
  };
}
