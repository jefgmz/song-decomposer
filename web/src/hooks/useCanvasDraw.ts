import { useEffect, useRef } from "react";
import type { RefObject } from "react";

/** Draws a canvas now, when `deps` change and when it is resized (or shown after being hidden). */
export function useCanvasDraw(ref: RefObject<HTMLCanvasElement | null>, draw: () => void, deps: unknown[]): void {
  const drawRef = useRef(draw);
  drawRef.current = draw;
  useEffect(() => {
    drawRef.current();
    // The caller lists what the drawing depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let raf = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => drawRef.current());
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [ref]);
}
