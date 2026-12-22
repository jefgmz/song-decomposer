// Time-based helpers for the arrangement timeline. Positions always come from start_s / time_s
// (docs/api.md): bars are only counted when there is no arrangement and the ruler is derived from tempo.
import type { Section, SongReport } from "../api/types";

/** Start time of every bar. From arrangement.bars when present, otherwise from BPM + first downbeat. */
export function barStarts(report: SongReport, duration: number): number[] {
  const bars = report.arrangement?.bars;
  if (bars && bars.length) return bars.map((b) => b.start_s);
  const bpm = report.tempo?.bpm.value;
  if (!bpm || bpm <= 0) return [];
  const barLen = (60 / bpm) * 4;
  let t0 = report.tempo?.first_downbeat_s.value ?? 0;
  while (t0 - barLen >= 0) t0 -= barLen;
  const out: number[] = [];
  for (let t = t0; t < duration; t += barLen) out.push(t);
  return out;
}

/** Index of the bar that contains `t` (binary search), or -1 before the first bar. */
export function barIndexAt(starts: number[], t: number): number {
  let lo = 0;
  let hi = starts.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (starts[mid] <= t) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

export function sectionAt(sections: Section[] | undefined, t: number): Section | null {
  if (!sections) return null;
  return sections.find((s) => t >= s.start_s && t < s.end_s) ?? null;
}

/** Reads a CSS custom property (canvas cannot use var()). */
export function cssVar(name: string, fallback = "#888"): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/** "var(--stem-bass)" → resolved color. */
export function resolveColor(c: string): string {
  const m = /^var\((--[\w-]+)\)$/.exec(c);
  return m ? cssVar(m[1]) : c;
}
