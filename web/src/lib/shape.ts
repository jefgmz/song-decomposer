import type { SongReport, SongShape } from "../api/types";
import { STEMS } from "../api/types";

/** The shape of a song from its full report: one column per bar. The library gets it from the backend. */
export function shapeOf(report: SongReport): SongShape | null {
  const energy = report.arrangement?.energy_curve;
  const share = report.roles?.by_bar;
  if (!energy?.length || !share) return null;
  const n = Math.min(energy.length, ...STEMS.map((s) => share[s]?.length ?? 0));
  if (!n) return null;
  return Object.fromEntries(STEMS.map((s) => [s, share[s].slice(0, n).map((v, i) => v * energy[i] * 100)])) as SongShape;
}
