import type { Note, Section } from "../../api/types";
import { pct } from "../../lib/format";
import type { RollKind } from "../../lib/notes";
import { DRUM_LANES, drumOf, firstNoteFrom, pitchName } from "../../lib/notes";
import { INSTRUMENT_NAME } from "../../lib/vocab";
import { t } from "../../i18n";

/** A note slightly ahead of a section's first downbeat belongs to that section. */
const EARLY_S = 0.03;
const LANES = [...DRUM_LANES].reverse();

function countBy<K>(notes: Note[], key: (n: Note) => K): Map<K, number> {
  const out = new Map<K, number>();
  for (const n of notes) out.set(key(n), (out.get(key(n)) ?? 0) + 1);
  return out;
}

function topPitches(notes: Note[]): string {
  return [...countBy(notes, (n) => n[2])]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([p, c]) => `${pitchName(p)} (${pct(c / notes.length)})`)
    .join(", ");
}

/** One sentence that stands for the drawing. */
export function describeNotes(kind: RollKind, notes: Note[]): string {
  if (!notes.length) return t("roll.empty");
  if (kind === "bass") return t("roll.bassSummary", { n: notes.length, top: topPitches(notes) });
  const by = countBy(notes, (n) => drumOf(n[2]));
  return t("roll.drumsSummary", { lanes: LANES.map((d) => t("roll.laneHits", { inst: INSTRUMENT_NAME[d], n: by.get(d) ?? 0 })).join("; ") });
}

/** The roll as text: what each section holds. */
export function NotesTable({ kind, notes, sections }: { kind: RollKind; notes: Note[]; sections: Section[] | undefined }) {
  const parts = sections?.length
    ? sections.map((s) => ({
        key: String(s.index),
        name: s.name,
        bars: `${s.start_bar + 1}–${s.end_bar}`,
        notes: notes.slice(firstNoteFrom(notes, s.start_s - EARLY_S), firstNoteFrom(notes, s.end_s - EARLY_S)),
      }))
    : [{ key: "all", name: t("roll.wholeTrack"), bars: "–", notes }];
  return (
    <details className="roll__text">
      <summary>{t("roll.bySection")}</summary>
      <div className="table-scroll" role="region" aria-label={t("roll.bySection")} tabIndex={0}>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{t("roll.colSection")}</th>
              <th scope="col">{t("roll.colBars")}</th>
              {kind === "bass" ? (
                <>
                  <th scope="col" className="num">{t("roll.colNotes")}</th>
                  <th scope="col">{t("roll.colTop")}</th>
                </>
              ) : (
                LANES.map((d) => (
                  <th key={d} scope="col" className="num">
                    {INSTRUMENT_NAME[d]}
                  </th>
                ))
              )}
            </tr>
          </thead>
          <tbody>
            {parts.map((p) => {
              const by = kind === "drums" ? countBy(p.notes, (n) => drumOf(n[2])) : null;
              return (
                <tr key={p.key}>
                  <th scope="row">{p.name}</th>
                  <td className="readout">{p.bars}</td>
                  {by ? (
                    LANES.map((d) => (
                      <td key={d} className="num readout">
                        {by.get(d) ?? 0}
                      </td>
                    ))
                  ) : (
                    <>
                      <td className="num readout">{p.notes.length}</td>
                      <td className="readout">{p.notes.length ? topPitches(p.notes) : "–"}</td>
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}
