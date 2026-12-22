/** Scroll behavior that respects prefers-reduced-motion. */
export const scrollBehavior = (): ScrollBehavior => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

/** True when a key press belongs to a field or a dialog, so global shortcuts must ignore it. */
export function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.closest("input:not([type=checkbox], [type=range]), textarea, select, [contenteditable=true], dialog, [role=dialog]") !== null;
}
