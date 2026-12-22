import { labels } from "../i18n";

/** Names of the report's spectral bands. */
const BAND_NAMES: Readonly<Record<string, string>> = labels({
  sub: "band.sub",
  bass: "band.bass",
  low_mid: "band.low_mid",
  mid: "band.mid",
  high_mid: "band.high_mid",
  air: "band.air",
});
export const bandName = (key: string): string => BAND_NAMES[key] ?? key;
