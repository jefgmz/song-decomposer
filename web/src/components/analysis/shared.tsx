import type { ReactNode } from "react";
import type { Measured } from "../../api/types";
import { tier } from "../../lib/confidence";
import { getLang, t, tn } from "../../i18n";
import { keyName } from "../../lib/format";
import { ConfDots, MeasuredValue } from "../common/Confidence";
import { Review } from "../qa/Review";

/** One measured fact: value on top, sentence-case label under it, confidence dots when it has one. */
export function Stat({
  label,
  children,
  m,
  hint,
  claim,
}: {
  label: string;
  children: ReactNode;
  m?: Pick<Measured<unknown>, "confidence">;
  hint?: string;
  /** ClaimId reviewable by ear (adds ✓ ✗ ?). */
  claim?: string;
}) {
  return (
    <div className="stat">
      <div className="stat__value">
        {m ? <MeasuredValue m={m}>{children}</MeasuredValue> : children}
        {m && <ConfDots c={m.confidence} />}
        {claim && <Review claim={claim} />}
      </div>
      <div className="stat__label">{label}</div>
      {hint && <div className="stat__hint">{hint}</div>}
    </div>
  );
}

export function Panel({
  id,
  title,
  lead,
  children,
  className,
  as: Heading = "h3",
}: {
  id?: string;
  title: string;
  lead?: ReactNode;
  children: ReactNode;
  className?: string;
  /** Heading level, so panels keep the page outline in order. */
  as?: "h2" | "h3";
}) {
  return (
    <div className={className ? `panel ${className}` : "panel"} id={id}>
      <Heading className="panel__title">{title}</Heading>
      {lead && <p className="panel__lead">{lead}</p>}
      {children}
    </div>
  );
}

/** Shown when a report section is missing (old analysis or skipped analyzer). */
export function MissingSection({ what, reason }: { what: string; reason?: string | null }) {
  return (
    <div className="missing">
      <p>{tn("missing.body", { what: <strong>{what}</strong> })}</p>
      <p className="muted">{reason ? t("missing.skipped", { reason }) : t("missing.old")}</p>
    </div>
  );
}

/** Sentences of the report in the notation of the rest of the page: "G# minor" → "G♯ minor"; in Spanish also 9.2 → 9,2. */
export function localize(text: string): string {
  const es = getLang() === "es";
  return text
    .replace(/(\d)\.(\d)/g, es ? "$1,$2" : "$1.$2")
    .replace(/~−/g, "−")
    .replace(/(\d)%/g, es ? "$1\u00a0%" : "$1%")
    .replace(/\b([A-G])([#b]?) (minor|major)\b/g, (key) => keyName(key))
    .replace(/\b([A-G])#/g, "$1♯");
}

/** The backend writes its sentences for report.md too: render its **bold** and `code` spans. */
export function inlineMarkdown(text: string): ReactNode[] {
  return localize(text).split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4)
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
      return <code key={i}>{part.slice(1, -1)}</code>;
    return part;
  });
}

/** Summary sentences from the backend (already hedged by confidence there). */
export function Summary({ lines }: { lines: string[] | undefined }) {
  if (!lines?.length) return null;
  return (
    <ul className="summary">
      {lines.map((l, i) => (
        <li key={i}>{inlineMarkdown(l)}</li>
      ))}
    </ul>
  );
}

export function lowClass(c: number): string {
  return tier(c) === "low" ? "is-low" : "";
}

/** Text for a measured enum per confidence: firm, "probably …", or dimmed "possibly …". */
export function hedged(c: number, text: string): string {
  const level = tier(c);
  if (level === "high") return text;
  const rest = `${text.charAt(0).toLowerCase()}${text.slice(1)}`;
  return t(level === "medium" ? "hedge.medium" : "hedge.low", { text: rest });
}
