import { bandName } from "../../lib/bands";
import type { SpectrumDiff } from "../../api/types";
import { db, hz } from "../../lib/format";
import { SIDES, SIDE_COLOR, SIDE_NAME } from "./sides";
import { t } from "../../i18n";

/** What the references span in a band, only against a profile. */
const spanOf = (s: SpectrumDiff): [number, number] | null => (s.b_lo_db != null && s.b_hi_db != null ? [s.b_lo_db, s.b_hi_db] : null);

/** Paired bars per band around the average, and the difference (yours − reference) under each pair. */
export function SpectrumCompare({ spectrum, profile }: { spectrum: SpectrumDiff[]; profile: boolean }) {
  if (!spectrum.length) return <p className="muted">{t("spec.none")}</p>;
  const range = Math.max(6, ...spectrum.flatMap((s) => [s.a_db, s.b_db, ...(spanOf(s) ?? [])].map(Math.abs))) * 1.08;
  const refName = profile ? t("rows.profile") : SIDE_NAME.b;
  const largest = Math.max(...spectrum.map((s) => Math.abs(s.diff_db)));
  return (
    <div className="spec">
      <ul className="legend spec__legend">
        {SIDES.map((s) => (
          <li key={s}>
            <span className="legend__sw" style={{ background: SIDE_COLOR[s] }} aria-hidden="true" /> {s === "b" ? refName : SIDE_NAME[s]}
          </li>
        ))}
        {spectrum.some(spanOf) && (
          <li>
            <span className="legend__sw spec__span-sw" aria-hidden="true" /> {t("spec.refRange")}
          </li>
        )}
      </ul>
      <ul className="spec__bands">
        {spectrum.map((s) => {
          const span = spanOf(s);
          const values =
            t("spec.values", { a: db(s.a_db), ref: profile ? t("spec.median") : t("spec.reference"), b: db(s.b_db) }) +
            (span ? t("spec.range", { lo: db(span[0]), hi: db(span[1]) }) : "");
          return (
            <li key={s.name} className="spec__band" title={`${bandName(s.name)} (${hz(s.lo_hz)}–${hz(s.hi_hz)}): ${values}`}>
              <span className="spec__plot" aria-hidden="true">
                {SIDES.map((side) => {
                  const v = side === "a" ? s.a_db : s.b_db;
                  const h = (Math.abs(v) / range) * 50;
                  return (
                    <span key={side} className="spec__slot">
                      <span
                        className={v >= 0 ? "spec__bar spec__bar--up" : "spec__bar spec__bar--down"}
                        style={{ background: SIDE_COLOR[side], height: `${h}%`, ...(v >= 0 ? { bottom: "50%" } : { top: "50%" }) }}
                      />
                    </span>
                  );
                })}
                {span && (
                  <span
                    className="spec__span"
                    style={{ bottom: `${50 + (span[0] / range) * 50}%`, height: `${((span[1] - span[0]) / range) * 50}%` }}
                  />
                )}
              </span>
              <span className="spec__name">{bandName(s.name)}</span>
              <span className="faint readout spec__hz" aria-hidden="true">
                {hz(s.lo_hz)}
              </span>
              <span className="visually-hidden">
                {t("spec.diff", { values })}
              </span>
              <strong className={Math.abs(s.diff_db) === largest && largest > 0 ? "spec__diff spec__diff--max readout" : "spec__diff readout"}>{db(s.diff_db)}</strong>
            </li>
          );
        })}
      </ul>
      <p className="panel__foot muted">{t("spec.foot", { target: profile ? t("spec.theMedian") : t("spec.theRef") })}</p>
    </div>
  );
}
