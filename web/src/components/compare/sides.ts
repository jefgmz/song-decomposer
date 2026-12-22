import type { Side } from "../../audio/AbPlayer";
import { labels } from "../../i18n";

export const SIDES: readonly Side[] = ["a", "b"];
export const SIDE_NAME = labels<Side>({ a: "side.a", b: "side.b" });
export const SIDE_COLOR: Record<Side, string> = { a: "var(--cmp-a)", b: "var(--cmp-b)" };
