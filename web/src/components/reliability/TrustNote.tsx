import { Link } from "react-router-dom";
import { api } from "../../api";
import type { ReliabilityRow, SongReport } from "../../api/types";
import { useAsync } from "../../hooks/useAsync";
import { pct } from "../../lib/format";
import type { MsgKey } from "../../i18n";
import { t, tn, useT } from "../../i18n";

interface Said {
  claim: string;
  name: string;
  c: number;
}

/** The figures of this song that carry a probability, in the order a producer needs them. */
function said(r: SongReport): Said[] {
  const list: [string, MsgKey, { confidence: number } | null | undefined][] = [
    ["tempo.bpm", "trust.tempo", r.tempo?.bpm],
    ["tempo.metre", "trust.metre", r.tempo?.metre],
    ["tempo.downbeat", "trust.downbeat", r.tempo?.metre ? r.tempo.first_downbeat_s : null],
    ["key", "trust.key", r.key?.key],
    ["groove.feel", "trust.feel", r.groove?.feel],
    ["groove.swing_16", "trust.swing", r.groove?.swing_16],
    ["patterns.best", "trust.pattern", r.patterns?.best],
  ];
  return list.flatMap(([claim, name, m]) => (m ? [{ claim, name: t(name), c: m.confidence }] : []));
}

const join = (parts: string[]) => (parts.length < 2 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")}${t("common.and")}${parts[parts.length - 1]}`);
const figures = (list: Said[]) => join(list.map((s) => `${s.name} (${pct(Math.min(0.99, s.c))})`));

/** What to believe and what to check by ear, for this song. */
export function TrustNote({ report }: { report: SongReport }) {
  const { lang } = useT();
  const table = useAsync(() => api.reliability().catch((): ReliabilityRow[] => []), `reliability|${lang}`);
  const all = said(report).sort((a, b) => b.c - a.c);
  const firm = all.filter((s) => s.c >= 0.8);
  const doubtful = all.filter((s) => s.c < 0.6).reverse();
  const present: Record<string, unknown> = {
    "arrangement.section": report.arrangement,
    "sound.sidechain": report.sound?.sidechain.detected.value || null,
    "roles.protagonist": report.roles,
    "bassline.notes": report.bassline,
  };
  // "sin medir" is a contract value (docs/api.md), the same in every language.
  const unchecked = (table.data ?? []).filter((r) => r.grade === "sin medir" && present[r.claim]).map((r) => r.label.toLowerCase());
  if (!all.length) return null;
  return (
    <section className="trust" aria-label={t("trust.label")}>
      {firm.length > 0 && (
        <p>
          {tn("trust.firm", { b: <strong>{t("trust.firmB")}</strong>, list: figures(firm) })}
        </p>
      )}
      {doubtful.length > 0 && (
        <p>
          <strong>{t("trust.check")}</strong> {figures(doubtful)}.
        </p>
      )}
      {unchecked.length > 0 && (
        <p className="muted">
          {t("trust.unchecked", { list: join(unchecked) })} <Link to="/qa">{t("trust.how")}</Link>
        </p>
      )}
    </section>
  );
}
