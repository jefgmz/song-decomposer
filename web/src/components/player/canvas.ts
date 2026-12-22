// Canvas drawing for the timeline: DPR-aware sizing, the waveform of a stem, and its activity by bar for
// analyses without separated audio.
import type { BarInfo, Section, Stem } from "../../api/types";
import { resolveColor } from "../../lib/timeline";

export function fitCanvas(canvas: HTMLCanvasElement): CanvasRenderingContext2D | null {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return null;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return ctx;
}

export function drawWaveform(
  canvas: HTMLCanvasElement,
  peaks: number[] | undefined,
  sr: number,
  duration: number,
  color: string,
  sections: Section[] | undefined,
): void {
  const ctx = fitCanvas(canvas);
  if (!ctx) return;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const mid = h / 2;
  if (!peaks?.length || duration <= 0) return;

  // Each stem fills its own track, as clips do in a DAW: a quiet one still shows its shape.
  let top = 0;
  for (const v of peaks) if (v > top) top = v;
  const scale = (h - 4) / Math.max(0.08, top);
  ctx.fillStyle = resolveColor(color);
  const step = 2; // px per column: 1.5 px and a gap
  for (let x = 0; x < w; x += step) {
    const i0 = Math.floor((x / w) * duration * sr);
    const i1 = Math.max(i0 + 1, Math.floor(((x + step) / w) * duration * sr));
    let peak = 0;
    let sum = 0;
    for (let i = i0; i < i1 && i < peaks.length; i++) {
      if (peaks[i] > peak) peak = peaks[i];
      sum += peaks[i];
    }
    if (peak < 0.004) continue; // silence is empty, not a line
    const outer = Math.max(1, peak * scale);
    const inner = Math.max(1, (sum / (i1 - i0)) * scale);
    ctx.globalAlpha = 0.45;
    ctx.fillRect(x, mid - outer / 2, step - 0.5, outer);
    ctx.globalAlpha = 1;
    ctx.fillRect(x, mid - inner / 2, step - 0.5, inner);
  }
  ctx.fillStyle = resolveColor("var(--bg)");
  for (const s of sections ?? []) if (s.start_bar > 0) ctx.fillRect(Math.round((s.start_s / duration) * w) - 1, 0, 2, h);
}

/** Activity 0..1 per stem over time: from arrangement bars, or from stem peaks in 1 s buckets. */
export interface LaneData {
  segments: { start: number; end: number; value: number }[];
}

export function lanesFromBars(bars: BarInfo[], stem: Stem): LaneData {
  return { segments: bars.map((b) => ({ start: b.start_s, end: b.end_s, value: b.layers[stem] })) };
}

export function drawLane(canvas: HTMLCanvasElement, lane: LaneData, duration: number, color: string): void {
  const ctx = fitCanvas(canvas);
  if (!ctx || duration <= 0) return;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const c = resolveColor(color);
  ctx.fillStyle = c;
  for (const seg of lane.segments) {
    const v = Math.max(0, Math.min(1, seg.value));
    if (v < 0.04) continue;
    const x0 = (seg.start / duration) * w;
    const x1 = (seg.end / duration) * w;
    // Intensity as opacity, plus a level bar that grows from the bottom: readable for color-blind users too.
    ctx.globalAlpha = 0.18 + 0.62 * v;
    const bh = Math.max(2, v * h);
    ctx.fillRect(x0, h - bh, Math.max(1, x1 - x0 - 0.5), bh);
  }
  ctx.globalAlpha = 1;
}
