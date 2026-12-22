// Pure helpers for the comparison page and the recipe.
import type { CompareRow, CompareSide, Comparison, Section } from "../api/types";

/** Limit of `GET /api/compare`. */
export const MAX_REFERENCES = 20;

/** What a backend may answer: older ones do not send the fields of several references. */
export type ComparisonResponse = Omit<Comparison, "references" | "profile"> & Partial<Pick<Comparison, "references" | "profile">>;

export function withReferences(c: ComparisonResponse): Comparison {
  const { id, filename, bpm } = c.b;
  return { ...c, references: c.references?.length ? c.references : [{ id, filename, bpm }], profile: c.profile ?? false };
}

export interface SharedSection {
  key: string;
  name: string;
  a: Section;
  b: Section;
}

/**
 * Identity of a section across tracks. The backend numbers a label only when it repeats, so a track
 * with a single "Drop" matches the "Drop 1" of another one.
 */
function sectionKey(name: string): string {
  return name.trim().toLowerCase().replace(/^(\D+?) 1(?= \(|$)/, "$1");
}

/** Sections that exist in both tracks, in the order of track A. */
export function sharedSections(a: Section[], b: Section[]): SharedSection[] {
  const byKey = new Map<string, Section>();
  for (const s of b) {
    const key = sectionKey(s.name);
    if (!byKey.has(key)) byKey.set(key, s);
  }
  const seen = new Set<string>();
  return a.flatMap((s) => {
    const key = sectionKey(s.name);
    const other = byKey.get(key);
    if (!other || seen.has(key)) return [];
    seen.add(key);
    return [{ key, name: s.name.length >= other.name.length ? s.name : other.name, a: s, b: other }];
  });
}

/** Position in (fractional) bars for a time, from the sections; proportional when there are none. */
export function barPosition(side: CompareSide, t: number): number {
  const { sections, total_bars, duration_s } = side;
  if (!sections.length) return duration_s > 0 ? Math.min(1, t / duration_s) * total_bars : 0;
  if (t <= sections[0].start_s) return sections[0].start_bar;
  for (const s of sections) {
    if (t < s.end_s) return s.start_bar + (Math.max(0, t - s.start_s) / Math.max(0.001, s.end_s - s.start_s)) * (s.end_bar - s.start_bar);
  }
  return sections[sections.length - 1].end_bar;
}

/** Map from `group` to its items, both in order of appearance. */
export function groupBy<T extends { group: string }>(items: T[]): Map<string, T[]> {
  const by = new Map<string, T[]>();
  for (const it of items) {
    const list = by.get(it.group);
    if (list) list.push(it);
    else by.set(it.group, [it]);
  }
  return by;
}

// Row group ids of the comparison contract (docs/api.md), the same in every language.
const GROUPS = ["Mezcla", "Dinámica", "Groove", "Armonía", "Arreglo", "Roles"];

/** Comparison rows per group: known groups first in contract order, then the rest as they come. */
export function groupRows(rows: CompareRow[]): [string, CompareRow[]][] {
  const rank = (g: string) => (GROUPS.includes(g) ? GROUPS.indexOf(g) : GROUPS.length);
  return [...groupBy(rows)].sort(([x], [y]) => rank(x) - rank(y));
}
