// Canvas drawing of the piano roll. Only what falls inside the visible window is touched.
import { t } from "../../i18n";
import type { Note } from "../../api/types";
import { tier } from "../../lib/confidence";
import { firstNoteFrom } from "../../lib/notes";
import { barIndexAt, resolveColor } from "../../lib/timeline";
import { BRIGHT, SECTION_COLOR } from "../../lib/vocab";
import { fitCanvas } from "../player/canvas";
import type { Grid, Layout } from "./geometry";
import { RULER_H, SECTIONS_H, TOP, barEnd } from "./geometry";

export interface Scene {
  notes: Note[];
  longest: number;
  layout: Layout;
  grid: Grid;
  /** Seconds at the left edge, and pixels per second. */
  left: number;
  pps: number;
  hover: number | null;
}

/** Width of a drum hit: hits have no meaningful length. */
export const hitWidth = (grid: Grid, pps: number): number => Math.max(2, Math.min(10, (grid.barLen / grid.beatsPerBar / 4) * pps * 0.6));

/** Draws the window and returns how many notes are in it. */
export function drawRoll(canvas: HTMLCanvasElement, s: Scene): number {
  const ctx = fitCanvas(canvas);
  if (!ctx) return 0;
  const w = canvas.clientWidth;
  const { layout, grid, left, pps } = s;
  const { rows, rowH, height } = layout;
  const right = left + w / pps;
  const x = (t: number) => (t - left) * pps;
  const text = resolveColor("var(--text)");
  const faint = resolveColor("var(--faint)");
  const fontUi = getComputedStyle(canvas).fontFamily;

  ctx.fillStyle = "rgba(0,0,0,0.18)";
  ctx.fillRect(0, TOP, w, height - TOP);
  rows.forEach((r, i) => {
    if (!r.shaded) return;
    ctx.fillStyle = "rgba(0,0,0,0.16)";
    ctx.fillRect(0, TOP + i * rowH, w, rowH);
  });

  // Sections: a named band on top, and a faint tint behind the notes.
  ctx.textBaseline = "middle";
  for (const sec of grid.sections) {
    if (sec.end_s <= left || sec.start_s >= right) continue;
    const x0 = Math.max(0, x(sec.start_s));
    const x1 = Math.min(w, x(sec.end_s));
    const low = tier(sec.confidence) === "low";
    ctx.fillStyle = resolveColor(SECTION_COLOR[sec.label]);
    const bright = !low && BRIGHT.has(sec.label);
    ctx.globalAlpha = low ? 0.25 : 1;
    ctx.fillRect(x0, 0, x1 - x0 - 1, SECTIONS_H - 2);
    ctx.globalAlpha = 0.07;
    ctx.fillRect(x0, TOP, x1 - x0, height - TOP);
    ctx.globalAlpha = low ? 0.8 : 1;
    if (x1 - x0 > 24) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(x0, 0, x1 - x0 - 4, SECTIONS_H);
      ctx.clip();
      ctx.font = `600 11px ${fontUi}`;
      ctx.fillStyle = bright ? resolveColor("var(--accent-ink)") : text;
      ctx.fillText(low ? t("roll.possible", { name: sec.name }) : sec.name, x0 + 6, SECTIONS_H / 2 - 0.5);
      ctx.restore();
    }
    ctx.globalAlpha = 1;
  }

  // Bar grid: bar numbers thin out and the inner lines appear as there is room for them.
  const barPx = grid.barLen * pps;
  let every = 1;
  while (every * barPx < 40) every *= 2;
  const subdivisions = barPx / (grid.beatsPerBar * 4) >= 9 ? grid.beatsPerBar * 4 : barPx / grid.beatsPerBar >= 9 ? grid.beatsPerBar : 1;
  ctx.font = `11px ${fontUi}`;
  for (let b = Math.max(0, barIndexAt(grid.starts, left)); b < grid.starts.length && grid.starts[b] < right; b++) {
    const t0 = grid.starts[b];
    const major = b % every === 0;
    if (major || barPx >= 9) {
      ctx.fillStyle = major ? "rgba(226,232,242,0.26)" : "rgba(226,232,242,0.12)";
      ctx.fillRect(Math.round(x(t0)), major ? SECTIONS_H : TOP, 1, height);
    }
    if (major) {
      ctx.fillStyle = faint;
      ctx.fillText(String(b + 1), Math.round(x(t0)) + 4, SECTIONS_H + RULER_H / 2);
    }
    const len = barEnd(grid, b) - t0;
    for (let k = 1; k < subdivisions; k++) {
      ctx.fillStyle = k % (subdivisions / grid.beatsPerBar) === 0 ? "rgba(226,232,242,0.12)" : "rgba(226,232,242,0.05)";
      ctx.fillRect(Math.round(x(t0 + (k / subdivisions) * len)), TOP, 1, height);
    }
  }

  // Notes. Velocity reads as opacity in the bass, and as height too in the drum lanes.
  const colors = rows.map((r) => resolveColor(r.color));
  const drumW = hitWidth(grid, pps);
  let count = 0;
  for (let i = firstNoteFrom(s.notes, left - s.longest - drumW / pps); i < s.notes.length && s.notes[i][0] < right; i++) {
    const [start, dur, pitch, velocity] = s.notes[i];
    const row = layout.rowOf(pitch);
    const x0 = x(start);
    const v = Math.max(0, Math.min(1, velocity / 127));
    const width = layout.kind === "drums" ? drumW : Math.max(2, dur * pps - 1);
    if (row < 0 || x0 + width < 0) continue;
    count++;
    const h = layout.kind === "drums" ? 6 + (rowH - 12) * v : rowH - 2;
    const y = TOP + (row + 1) * rowH - h - (layout.kind === "drums" ? 3 : 1);
    ctx.globalAlpha = 0.4 + 0.6 * v;
    ctx.fillStyle = colors[row];
    ctx.fillRect(x0, y, width, h);
    if (i === s.hover) {
      ctx.globalAlpha = 1;
      ctx.strokeStyle = text;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x0 - 1, y - 1, width + 2, h + 2);
    }
  }
  ctx.globalAlpha = 1;
  return count;
}

/** Index of the note under a point (px from the canvas corner), or null. */
export function noteAt(s: Omit<Scene, "hover">, px: number, py: number): number | null {
  const row = Math.floor((py - TOP) / s.layout.rowH);
  if (row < 0 || row >= s.layout.rows.length) return null;
  const t = s.left + px / s.pps;
  const slack = 3 / s.pps;
  const drumLen = hitWidth(s.grid, s.pps) / s.pps;
  let best: number | null = null;
  let bestDist = Infinity;
  const from = firstNoteFrom(s.notes, t - slack - Math.max(s.longest, drumLen));
  for (let i = from; i < s.notes.length && s.notes[i][0] <= t + slack; i++) {
    const [start, dur, pitch] = s.notes[i];
    if (s.layout.rowOf(pitch) !== row) continue;
    const end = start + (s.layout.kind === "drums" ? drumLen : dur);
    const dist = t < start ? start - t : t > end ? t - end : 0;
    // On a tie, the later note: it is drawn on top.
    if (dist <= slack && dist <= bestDist) {
      best = i;
      bestDist = dist;
    }
  }
  return best;
}
