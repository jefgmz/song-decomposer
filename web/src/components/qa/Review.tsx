import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties, KeyboardEvent, RefObject } from "react";
import { createPortal } from "react-dom";
import type { ClaimReview, Verdict } from "../../api/types";
import type { ClaimSpec, CorrectionSpec } from "../../lib/claims";
import { VERDICT_NAME, correctionLabel } from "../../lib/claims";
import { useQa, useQaSnapshot } from "../../qa/context";
import type { MsgKey } from "../../i18n";
import { t, tn } from "../../i18n";

const VERDICTS: { v: Verdict; glyph: string; action: MsgKey; hint: MsgKey }[] = [
  { v: "ok", glyph: "✓", action: "review.okAction", hint: "review.okHint" },
  { v: "wrong", glyph: "✗", action: "review.wrongAction", hint: "review.wrongHint" },
  { v: "unsure", glyph: "?", action: "review.unsureAction", hint: "review.unsureHint" },
];

interface Props {
  claim: string;
  /** Overrides of the catalog entry (lib/claims.ts). */
  claimed?: string;
  label?: string;
  correction?: CorrectionSpec;
  className?: string;
}

/**
 * ✓ ✗ ? for one claim of the report. Subtle until hovered or focused, colored once it has a verdict.
 * ✗ and ? open a small popover to type the correct value and a note. Renders nothing when the backend
 * cannot store annotations, and outside review mode.
 */
export function Review({ claim, claimed, label, correction, className }: Props) {
  const qa = useQa();
  const snap = useQaSnapshot();
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLSpanElement>(null);
  const returnFocus = useRef<HTMLButtonElement | null>(null);

  if (!qa?.reviewing || snap.state === "loading" || snap.state === "unavailable") return null;
  const base = qa.byId.get(claim);
  const spec: ClaimSpec = {
    id: claim,
    group: claim.split(":")[0],
    label: label ?? base?.label ?? claim,
    claimed: claimed ?? base?.claimed ?? "",
    claimedLabel: base?.claimedLabel ?? claimed ?? "",
    correction: correction ?? base?.correction ?? { kind: "text" },
    where: base?.where ?? "",
    listenFrom: base?.listenFrom,
  };
  const review = snap.doc.claims[claim];
  const verdict = review?.verdict;

  const set = (r: ClaimReview | null) => qa.store.setReview(claim, r);

  const click = (v: Verdict, btn: HTMLButtonElement) => {
    returnFocus.current = btn;
    if (verdict === v) {
      set(null);
      setOpen(false);
      return;
    }
    set({ verdict: v, claimed: spec.claimed, correction: v === "ok" ? null : (review?.correction ?? null), note: review?.note ?? null });
    setOpen(v !== "ok");
  };

  const close = () => {
    setOpen(false);
    returnFocus.current?.focus();
  };

  const fix = verdict && verdict !== "ok" ? correctionLabel(spec, review?.correction) : "";
  const cls = ["review", verdict ? `review--${verdict}` : "review--none", className].filter(Boolean).join(" ");

  return (
    <span className={cls} ref={anchor} data-claim={claim}>
      <span className="review__btns" role="group" aria-label={t("review.group", { label: spec.label })} onKeyDown={roving}>
        {VERDICTS.map(({ v, glyph, action, hint }) => (
          <button
            key={v}
            type="button"
            tabIndex={(verdict ?? "ok") === v ? 0 : -1}
            className={`review__btn review__btn--${v}`}
            aria-pressed={verdict === v}
            aria-label={t("review.action", { action: t(action), label: spec.label })}
            title={verdict === v ? t("review.clickToRemove", { hint: t(hint) }) : t(hint)}
            onClick={(e) => click(v, e.currentTarget)}
          >
            <span aria-hidden="true">{glyph}</span>
          </button>
        ))}
      </span>
      {verdict && verdict !== "ok" && (
        <button
          type="button"
          className={fix || review?.note ? "review__fix" : "review__fix review__fix--empty"}
          onClick={(e) => {
            returnFocus.current = e.currentTarget;
            setOpen((o) => !o);
          }}
          aria-expanded={open}
          title={
            [fix && t("review.correctionTitle", { fix }), review?.note && t("review.noteTitle", { note: review.note })].filter(Boolean).join(". ") ||
            t("review.addTitle")
          }
        >
          {fix ? `→ ${fix}` : review?.note ? t("review.note") : verdict === "wrong" ? t("review.addCorrection") : t("review.addNote")}
        </button>
      )}
      {open && review && (
        <ReviewPopover
          anchor={anchor}
          spec={spec}
          review={review}
          onChange={(patch) => set({ ...review, ...patch, claimed: spec.claimed })}
          onRemove={() => {
            set(null);
            close();
          }}
          onClose={close}
        />
      )}
    </span>
  );
}

/** One tab stop per claim: arrows move between ✓ ✗ ?. */
function roving(e: KeyboardEvent<HTMLElement>) {
  const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
  if (!step) return;
  const btns = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("button"));
  const i = btns.indexOf(document.activeElement as HTMLButtonElement);
  if (i < 0) return;
  e.preventDefault();
  btns[(i + step + btns.length) % btns.length].focus();
}

// ---------------------------------------------------------------- popover

const OTHER = "__other";

function parseSelect(spec: Extract<CorrectionSpec, { kind: "select" }>, value: string | null | undefined) {
  let rest = value ?? "";
  let bar = "";
  // Stored as "drop, bar 33" or, from the Spanish UI, "drop, compás 33" (the backend reads both).
  const m = /(?:^|,\s*)(?:compás|compas|bar)\s+(\d+)\s*$/i.exec(rest);
  if (spec.bar && m) {
    bar = m[1];
    rest = rest.slice(0, m.index).trim();
  }
  if (!rest) return { sel: "", free: "", bar };
  if (spec.options.some((o) => o.value === rest)) return { sel: rest, free: "", bar };
  return { sel: spec.free ? OTHER : "", free: spec.free ? rest : "", bar };
}

function ReviewPopover({
  anchor,
  spec,
  review,
  onChange,
  onRemove,
  onClose,
}: {
  anchor: RefObject<HTMLSpanElement | null>;
  spec: ClaimSpec;
  review: ClaimReview;
  onChange: (patch: Partial<ClaimReview>) => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<CSSProperties>({ visibility: "hidden", top: 0, left: 0 });
  const id = useId();
  const c = spec.correction;
  const [sel, setSel] = useState(() => (c.kind === "select" ? parseSelect(c, review.correction) : { sel: "", free: "", bar: "" }));

  // Fixed position next to the anchor, flipped to stay on screen; follows scrolling.
  useLayoutEffect(() => {
    const place = () => {
      const a = anchor.current?.getBoundingClientRect();
      const el = ref.current;
      if (!a || !el) return;
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const left = Math.max(8, Math.min(a.left, vw - w - 8));
      const below = a.bottom + 6;
      const top = below + h > vh - 8 && a.top - h - 6 > 8 ? a.top - h - 6 : below;
      setPos({ left, top });
    };
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [anchor]);

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("select, input, textarea")?.focus({ preventScroll: true });
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (ref.current?.contains(target) || anchor.current?.contains(target)) return;
      onClose();
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
    // Mount only: onClose identity changes every render.
  }, []);

  const updateSelect = (next: typeof sel) => {
    setSel(next);
    if (c.kind !== "select") return;
    const head = next.sel === OTHER ? next.free.trim() : next.sel;
    const bar = c.bar && next.bar.trim() ? t("review.barWord", { bar: next.bar.trim() }) : "";
    onChange({ correction: [head, bar].filter(Boolean).join(", ") || null });
  };

  const verdictText = review.verdict === "wrong" ? t("review.whatYouHear") : t("review.whatsOff");

  return createPortal(
    <div
      ref={ref}
      className={`review-pop review-pop--${review.verdict}`}
      role="dialog"
      aria-labelledby={`${id}-t`}
      style={pos}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <p className="review-pop__title" id={`${id}-t`}>
        <span className={`review-pop__verdict review-pop__verdict--${review.verdict}`}>{VERDICT_NAME[review.verdict]}</span> {spec.label}
      </p>
      {spec.claimedLabel && (
        <p className="review-pop__claimed">
          {tn("review.reportSays", { value: <strong>{spec.claimedLabel}</strong> })}
        </p>
      )}

      <div className="review-pop__fields">
        {c.kind === "select" ? (
          <>
            <label className="field">
              <span className="field__label">{verdictText}</span>
              <select value={sel.sel} onChange={(e) => updateSelect({ ...sel, sel: e.target.value })}>
                <option value="">{c.bar ? t("review.labelOk") : t("review.noCorrection")}</option>
                {c.options.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
                {c.free && <option value={OTHER}>{t("review.other")}</option>}
              </select>
            </label>
            {sel.sel === OTHER && (
              <label className="field">
                <span className="field__label">{t("review.typeIt")}</span>
                <input type="text" value={sel.free} onChange={(e) => updateSelect({ ...sel, free: e.target.value })} />
              </label>
            )}
            {c.bar && (
              <label className="field field--inline">
                <span className="field__label">{t("review.startsAt")}</span>
                <input
                  type="number"
                  min={1}
                  inputMode="numeric"
                  className="field__num"
                  value={sel.bar}
                  placeholder="–"
                  onChange={(e) => updateSelect({ ...sel, bar: e.target.value })}
                />
              </label>
            )}
          </>
        ) : (
          <label className="field">
            <span className="field__label">{verdictText}</span>
            <span className="field__row">
              <input
                type={c.kind === "number" ? "number" : "text"}
                inputMode={c.kind === "number" ? "decimal" : undefined}
                step={c.kind === "number" ? (c.step ?? "any") : undefined}
                className={c.kind === "number" ? "field__num" : undefined}
                placeholder={c.placeholder}
                value={review.correction ?? ""}
                onChange={(e) => onChange({ correction: e.target.value || null })}
              />
              {c.kind === "number" && c.unit && <span className="muted">{c.unit}</span>}
            </span>
          </label>
        )}
        <label className="field">
          <span className="field__label">{t("review.noteOptional")}</span>
          <textarea
            rows={2}
            value={review.note ?? ""}
            placeholder={review.verdict === "unsure" ? t("review.unsurePlaceholder") : t("review.notePlaceholder")}
            onChange={(e) => onChange({ note: e.target.value || null })}
          />
        </label>
      </div>

      <div className="review-pop__actions">
        <button type="button" className="btn btn--ghost btn--sm" onClick={onRemove}>
          {t("review.remove")}
        </button>
        <button type="button" className="btn btn--sm btn--primary" onClick={onClose}>
          {t("review.done")}
        </button>
      </div>
    </div>,
    document.body,
  );
}
