// Confidence policy (same as the Markdown report): ≥ 0.8 stated, 0.5–0.8 "probably",
// < 0.5 shown dimmed with a low-confidence mark, never as a firm claim.

import { labels } from "../i18n";

export type Tier = "high" | "medium" | "low";

export function tier(c: number): Tier {
  return c >= 0.8 ? "high" : c >= 0.5 ? "medium" : "low";
}

export const TIER_LABEL = labels<Tier>({
  high: "tier.high",
  medium: "tier.medium",
  low: "tier.low",
});
