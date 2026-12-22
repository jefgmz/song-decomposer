// Vertical layout and grid of the piano roll, shared by the canvas, the gutter and the hit test.
import type { Note, Section } from "../../api/types";
import { barIndexAt } from "../../lib/timeline";
import type { RollKind } from "../../lib/notes";
import { DRUM_LANES, drumOf, isBlackKey, pitchName } from "../../lib/notes";
import { INSTRUMENT_NAME, STEM_COLOR } from "../../lib/vocab";

export const SECTIONS_H = 20;
export const RULER_H = 18;
export const TOP = SECTIONS_H + RULER_H;

export interface Row {
  key: string;
  label: string;
  /** Black key, or every other drum lane. */
  shaded: boolean;
  color: string;
}

export interface Layout {
  kind: RollKind;
  rows: Row[];
  rowH: number;
  height: number;
  rowOf(pitch: number): number;
}

export function layoutFor(kind: RollKind, notes: Note[]): Layout {
  if (kind === "drums") {
    const rowH = 38;
    const rows = DRUM_LANES.map((d, i) => ({ key: d, label: INSTRUMENT_NAME[d], shaded: i % 2 === 1, color: `var(--drum-${d})` }));
    return { kind, rows, rowH, height: TOP + rows.length * rowH, rowOf: (p) => DRUM_LANES.indexOf(drumOf(p)) };
  }
  // At least an octave, with one free row on each side.
  let lo = Math.min(...minMax(notes)) - 1;
  let hi = Math.max(...minMax(notes)) + 1;
  while (hi - lo < 13) {
    hi++;
    if (hi - lo < 13) lo--;
  }
  const n = hi - lo + 1;
  const rowH = n <= 18 ? 15 : n <= 30 ? 11 : 8;
  const rows = Array.from({ length: n }, (_, i) => {
    const p = hi - i;
    const label = rowH >= 11 || p % 12 === 0 ? pitchName(p) : "";
    return { key: String(p), label, shaded: isBlackKey(p), color: STEM_COLOR.bass };
  });
  return { kind, rows, rowH, height: TOP + n * rowH, rowOf: (p) => hi - p };
}

function minMax(notes: Note[]): [number, number] {
  let lo = Infinity;
  let hi = -Infinity;
  for (const [, , p] of notes) {
    if (p < lo) lo = p;
    if (p > hi) hi = p;
  }
  return lo <= hi ? [lo, hi] : [36, 48];
}

export interface Grid {
  starts: number[];
  sections: Section[];
  beatsPerBar: number;
  /** Typical bar length in seconds. */
  barLen: number;
}

export function gridFor(starts: number[], sections: Section[] | undefined, timeSignature: string | undefined): Grid {
  const beats = parseInt(timeSignature ?? "", 10);
  const n = starts.length;
  return {
    starts,
    sections: sections ?? [],
    beatsPerBar: beats >= 1 && beats <= 16 ? beats : 4,
    barLen: n > 1 && starts[n - 1] > starts[0] ? (starts[n - 1] - starts[0]) / (n - 1) : 2,
  };
}

export const barEnd = (g: Grid, bar: number): number => g.starts[bar + 1] ?? g.starts[bar] + g.barLen;

/** "17.3.2": bar, beat and sixteenth, as DAWs write it. Null before the first bar. */
export function positionOf(g: Grid, t: number): string | null {
  // A hit slightly ahead of the grid belongs to the step it pushes, not to the previous one.
  const early = g.barLen / g.beatsPerBar / 8;
  const bar = barIndexAt(g.starts, t + early);
  if (bar < 0) return null;
  const f = Math.max(0, (t + early - g.starts[bar]) / (barEnd(g, bar) - g.starts[bar]));
  const step = Math.min(g.beatsPerBar * 4 - 1, Math.floor(f * g.beatsPerBar * 4));
  return `${bar + 1}.${Math.floor(step / 4) + 1}.${(step % 4) + 1}`;
}
