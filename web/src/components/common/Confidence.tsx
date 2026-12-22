import type { ReactNode } from "react";
import type { Measured } from "../../api/types";
import { TIER_LABEL, tier } from "../../lib/confidence";
import { t } from "../../i18n";
import { pct } from "../../lib/format";

/** Three-dot confidence meter: ●●● high, ●●○ medium, ●○○ low. */
export function ConfDots({ c }: { c: number }) {
  const level = tier(c);
  const filled = level === "high" ? 3 : level === "medium" ? 2 : 1;
  const label = t("conf.label", { tier: TIER_LABEL[level], pct: pct(c) });
  return (
    <span className={`conf conf--${level}`} title={label} role="img" aria-label={label}>
      {[0, 1, 2].map((i) => (
        <span key={i} className={i < filled ? "conf__dot conf__dot--on" : "conf__dot"} />
      ))}
    </span>
  );
}

/** "87% sure": the chance that the value is right, next to its name. */
export function Sure({ c }: { c: number }) {
  return (
    <span className={`sure sure--${tier(c)}`} title={t("conf.sureTitle")}>
      {c >= 0.995 ? t("conf.measured") : t("conf.sure", { pct: pct(Math.min(c, 0.99)) })}
    </span>
  );
}

/**
 * A measured value rendered per the confidence policy: firm when high, "prob." prefix when medium,
 * dimmed with a "?" mark when low.
 */
export function MeasuredValue({
  m,
  children,
  hedgeMedium = false,
}: {
  m: Pick<Measured<unknown>, "confidence">;
  children: ReactNode;
  hedgeMedium?: boolean;
}) {
  const level = tier(m.confidence);
  return (
    <span className={`mv mv--${level}`} title={t("conf.label", { tier: TIER_LABEL[level], pct: pct(m.confidence) })}>
      {hedgeMedium && level === "medium" && <span className="mv__hedge">{t("conf.probably")}</span>}
      {children}
      {level === "low" && (
        <span className="mv__low" role="img" aria-label={t("conf.lowMark")}>
          ?
        </span>
      )}
    </span>
  );
}

export function ConfidenceLegend() {
  return (
    <ul className="conf-legend" aria-label={t("conf.legend")}>
      <li>
        <ConfDots c={0.9} /> {t("conf.legendHigh")}
      </li>
      <li>
        <ConfDots c={0.65} /> {t("conf.legendMedium")}
      </li>
      <li>
        <ConfDots c={0.3} /> {t("conf.legendLow")}
      </li>
    </ul>
  );
}
