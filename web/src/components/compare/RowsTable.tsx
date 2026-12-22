import { Fragment } from "react";
import type { CompareRow, RowRange, RowStatus } from "../../api/types";
import { tier } from "../../lib/confidence";
import { groupRows } from "../../lib/compare";
import { ConfDots } from "../common/Confidence";
import { inlineMarkdown } from "../analysis/shared";
import type { MsgKey } from "../../i18n";
import { labels, t } from "../../i18n";

const STATUS: Record<RowStatus, { glyph: string; label: MsgKey }> = {
  match: { glyph: "=", label: "rows.match" },
  close: { glyph: "≈", label: "rows.close" },
  far: { glyph: "≠", label: "rows.far" },
  info: { glyph: "i", label: "rows.info" },
};

/** Row groups are fixed ids from the backend (docs/api.md), named here in the current language. */
const GROUP_NAME: Readonly<Record<string, string>> = labels({
  Mezcla: "cmpGroup.Mezcla",
  Dinámica: "cmpGroup.Dinámica",
  Groove: "cmpGroup.Groove",
  Armonía: "cmpGroup.Armonía",
  Arreglo: "cmpGroup.Arreglo",
  Roles: "cmpGroup.Roles",
});

export const rowId = (key: string) => `fila-${key}`;

export function RowsTable({ rows, profile }: { rows: CompareRow[]; profile: boolean }) {
  if (!rows.length) return <p className="muted">{t("rows.none")}</p>;
  return (
    <table className="table cmp-rows">
      <thead>
        <tr>
          <th scope="col">{t("rows.what")}</th>
          <th scope="col">{t("rows.yourTrack")}</th>
          <th scope="col">{profile ? t("rows.profile") : t("rows.reference")}</th>
          <th scope="col">{t("rows.status")}</th>
        </tr>
      </thead>
      <tbody>
        {groupRows(rows).map(([group, list]) => (
          <Fragment key={group}>
            <tr className="cmp-rows__group">
              <th scope="colgroup" colSpan={4}>
                {GROUP_NAME[group] ?? group}
              </th>
            </tr>
            {list.map((r) => (
              <Row key={r.key} r={r} />
            ))}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

function Row({ r }: { r: CompareRow }) {
  const low = tier(r.confidence) === "low";
  const st = STATUS[r.status] ?? STATUS.info;
  return (
    <tr id={rowId(r.key)} tabIndex={-1} className={low ? "is-low" : undefined}>
      <th scope="row">
        <span className="cmp-rows__label">
          {r.label} <ConfDots c={r.confidence} />
        </span>
        {r.advice && (
          <span className="cmp-rows__advice">
            {low && t("rows.possible")}
            {inlineMarkdown(r.advice)}
          </span>
        )}
      </th>
      <td className="readout">{r.a}</td>
      <td className="readout">
        {r.b}
        {r.range && <RangeTrack range={r.range} />}
      </td>
      <td>
        <span className={`cmp-status cmp-status--${r.status}`}>
          <span aria-hidden="true">{st.glyph}</span> {t(st.label)}
        </span>
      </td>
    </tr>
  );
}

/** The references' range as a small track with the user's value on it; an arrow when it falls outside. */
function RangeTrack({ range }: { range: RowRange }) {
  const { lo, hi, a_pos } = range;
  // Nothing to draw between two equal ends.
  if (lo === hi) return <span className="range range__same">{t("rows.allSame")}</span>;
  const where = !Number.isFinite(a_pos) ? null : a_pos < 0 ? "below" : a_pos > 1 ? "above" : "inside";
  return (
    <span className="range">
      <span className="range__track" aria-hidden="true">
        {where === "inside" && <span className="range__mark" style={{ left: `${a_pos * 100}%` }} />}
        {(where === "below" || where === "above") && <span className={`range__arrow range__arrow--${where}`} />}
      </span>
      <span className="range__ends" aria-hidden="true">
        <span>{lo}</span>
        <span>{hi}</span>
      </span>
      <span className="visually-hidden">
        {t("rows.range", { lo, hi })}
        {where && t(where === "inside" ? "rows.inside" : where === "below" ? "rows.below" : "rows.above")}
      </span>
    </span>
  );
}
