import { useLayoutEffect } from "react";
import type { RefObject } from "react";

/**
 * Publishes on the page the height of a sticky bar (--bar-h) and how much of it stays on screen once
 * pinned (--sticky-h; less when it has a negative `top`), so anchors and focus land below it.
 */
export function useStickyHeight(sticky: RefObject<HTMLElement | null>, page: RefObject<HTMLElement | null>): void {
  useLayoutEffect(() => {
    const el = sticky.current;
    const target = page.current;
    if (!el || !target) return;
    const ro = new ResizeObserver(() => {
      const height = el.offsetHeight;
      target.style.setProperty("--bar-h", `${height}px`);
      const { position, top } = getComputedStyle(el);
      target.style.setProperty("--sticky-h", position === "sticky" ? `${Math.max(0, height + (parseFloat(top) || 0))}px` : "0px");
    });
    ro.observe(el);
    ro.observe(target);
    return () => ro.disconnect();
  }, [sticky, page]);
}
