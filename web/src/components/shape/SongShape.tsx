import { useRef } from "react";
import type { SongShape as Shape } from "../../api/types";
import { STEMS } from "../../api/types";
import { useCanvasDraw } from "../../hooks/useCanvasDraw";
import { resolveColor } from "../../lib/timeline";
import { t } from "../../i18n";
import { pct } from "../../lib/format";
import { STEM_COLOR, STEM_NAME } from "../../lib/vocab";
import { fitCanvas } from "../player/canvas";

/**
 * The song at a glance: one column per moment, as tall as its energy and split in the colors of the stems
 * that sound. Where the drums drop out or the bass comes in is visible without reading anything.
 */
export function SongShape({ shape, className }: { shape: Shape; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useCanvasDraw(ref, () => ref.current && draw(ref.current, shape), [shape]);
  return <canvas ref={ref} className={className ? `shape ${className}` : "shape"} role="img" aria-label={describe(shape)} />;
}

function describe(shape: Shape): string {
  const n = shape.drums.length;
  const parts = STEMS.map((s) => {
    const on = shape[s].filter((v) => v > 4).length / n;
    return on > 0.02 ? t("shape.stemShare", { stem: STEM_NAME[s], pct: pct(on) }) : null;
  }).filter(Boolean);
  return t("shape.label", { parts: parts.join(", ") });
}

function draw(canvas: HTMLCanvasElement, shape: Shape): void {
  const ctx = fitCanvas(canvas);
  if (!ctx) return;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const n = shape.drums.length;
  // Columns of at least 3 px, so there is room for the gap: several bars share one when they do not fit.
  const cols = Math.max(1, Math.min(n, Math.floor(w / 3)));
  const top = Math.max(1, ...shape.drums.map((_, i) => STEMS.reduce((a, s) => a + shape[s][i], 0)));
  const colors = STEMS.map((s) => resolveColor(STEM_COLOR[s]));
  for (let c = 0; c < cols; c++) {
    const a = Math.floor((c * n) / cols);
    const b = Math.max(a + 1, Math.floor(((c + 1) * n) / cols));
    const x0 = Math.round((c * w) / cols);
    const x1 = Math.round(((c + 1) * w) / cols);
    let y = h;
    STEMS.forEach((s, k) => {
      let sum = 0;
      for (let i = a; i < b; i++) sum += shape[s][i];
      const height = (sum / (b - a) / top) * h;
      if (height < 0.75) return;
      ctx.fillStyle = colors[k];
      ctx.fillRect(x0, y - height, x1 - x0 - 1, height);
      y -= height;
    });
  }
}
