// Pure helpers over the transcribed notes (docs/api.md §5). Notes are kept sorted by start time.
import type { DrumInstrument, Note } from "../api/types";

export type RollKind = "bass" | "drums";

const PITCHES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

/** Same octave numbering as the rest of the report: MIDI 60 is C4. */
export const pitchName = (p: number): string => `${PITCHES[((p % 12) + 12) % 12]}${Math.floor(p / 12) - 1}`;
export const pitchClass = (p: number): string => PITCHES[((p % 12) + 12) % 12];
export const isBlackKey = (p: number): boolean => pitchClass(p).length > 1;

export const DRUM_LANES: readonly DrumInstrument[] = ["hihat", "perc", "snare", "kick"];

/** GM drum pitch → lane. The backend writes 36, 38, 42 and 63; the neighbours cover other GM maps. */
export function drumOf(pitch: number): DrumInstrument {
  if (pitch === 35 || pitch === 36) return "kick";
  if (pitch >= 37 && pitch <= 40) return "snare";
  if (pitch === 42 || pitch === 44 || pitch === 46) return "hihat";
  return "perc";
}

/** Drops malformed notes and sorts the rest by start time. */
export function cleanNotes(notes: Note[] | undefined): Note[] {
  return (notes ?? []).filter((n) => Array.isArray(n) && n.length >= 4 && n.every(Number.isFinite) && n[1] >= 0).sort((a, b) => a[0] - b[0]);
}

/** Index of the first note that starts at or after `t`. */
export function firstNoteFrom(notes: Note[], t: number): number {
  let lo = 0;
  let hi = notes.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (notes[mid][0] < t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export const longestNote = (notes: Note[]): number => notes.reduce((max, n) => Math.max(max, n[1]), 0);
