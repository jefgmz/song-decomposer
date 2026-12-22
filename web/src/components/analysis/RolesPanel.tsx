import type { Arrangement, Roles, Stem } from "../../api/types";
import { STEMS } from "../../api/types";
import { tier } from "../../lib/confidence";
import { db, pct } from "../../lib/format";
import { STEM_COLOR, STEM_NAME, SUB_OWNER_NAME } from "../../lib/vocab";
import { ConfDots, MeasuredValue } from "../common/Confidence";
import { Review } from "../qa/Review";
import { labels, t, tn } from "../../i18n";

/** `character` values are fixed ids of the backend contract (docs/api.md), named here in the current language. */
const ROLE_CHARACTER: Readonly<Record<string, string>> = labels({
  protagonista: "roleChar.protagonista",
  acompañamiento: "roleChar.acompañamiento",
  textura: "roleChar.textura",
  ausente: "roleChar.ausente",
});
import { MissingSection, Panel, Summary, hedged } from "./shared";

export function RolesPanel({ roles, arrangement, skipped }: { roles: Roles | null | undefined; arrangement: Arrangement | null | undefined; skipped?: string }) {
  if (!roles) {
    return (
      <Panel title={t("roles.title")}>
        <MissingSection what={t("roles.missing")} reason={skipped} />
      </Panel>
    );
  }
  const p = roles.protagonist;
  const overlap = roles.low_end.kick_bass_overlap_db;
  return (
    <div className="grid">
      <Panel title={t("roles.who")} className="span-4 protagonist">
        <p className="protagonist__name">
          <MeasuredValue m={p}>{STEM_NAME[p.value]}</MeasuredValue> <Review claim="roles.protagonist" />
        </p>
        <p className="muted">
          {hedged(p.confidence, t("roles.isLead", { stem: STEM_NAME[p.value] }))}. <ConfDots c={p.confidence} />
        </p>
        <Summary lines={roles.summary} />
      </Panel>

      <Panel
        title={t("roles.weight")}
        lead={t("roles.weightLead")}
        className="span-8"
      >
        <StackedRoles byBar={roles.by_bar} arrangement={arrangement} leads={roles.by_section} />
      </Panel>

      <div className="span-8 stem-cards">
        {STEMS.map((s) => {
          const r = roles.stems.find((x) => x.stem === s);
          if (!r) return null;
          return (
            <div key={s} className="stem-card" style={{ ["--c" as string]: STEM_COLOR[s] }}>
              <span className="stem-card__name">
                <span className="legend__sw" style={{ background: STEM_COLOR[s] }} /> {STEM_NAME[s]}
              </span>
              <span className="stem-card__share readout">{pct(r.share)}</span>
              <span className="stem-card__label">{t("roles.ofMix")}</span>
              <span className="stem-card__presence">
                <span className="stem-card__bar">
                  <span style={{ transform: `scaleX(${r.presence})` }} />
                </span>
                {t("roles.presence", { pct: pct(r.presence) })}
              </span>
              <span className={`stem-card__char stem-card__char--${r.character}`}>{ROLE_CHARACTER[r.character] ?? r.character}</span>
            </div>
          );
        })}
      </div>

      <Panel title={t("roles.lowEnd")} className="span-4">
        <p className="lowend__owner">
          <MeasuredValue m={roles.low_end.sub_owner} hedgeMedium>
            <strong>{SUB_OWNER_NAME[roles.low_end.sub_owner.value] ?? roles.low_end.sub_owner.value}</strong>
          </MeasuredValue>{" "}
          {t("roles.ownsSub")} <ConfDots c={roles.low_end.sub_owner.confidence} /> <Review claim="roles.sub_owner" />
        </p>
        <div className="lowend__meter" aria-hidden="true">
          <span className="lowend__zero" />
          <span
            className={overlap < 0 ? "lowend__fill lowend__fill--clean" : "lowend__fill lowend__fill--clash"}
            style={{
              left: overlap < 0 ? `${50 - Math.min(50, (-overlap / 12) * 50)}%` : "50%",
              width: `${Math.min(50, (Math.abs(overlap) / 12) * 50)}%`,
            }}
          />
        </div>
        <div className="lowend__scale muted" aria-hidden="true">
          <span>{t("roles.clean")}</span>
          <span>{t("roles.clash")}</span>
        </div>
        <p className="muted">
          {tn("roles.overlap", { db: <strong className="readout">{db(overlap)}</strong> })}{" "}
          {overlap < -6 ? t("roles.overlapClear") : overlap < 0 ? t("roles.overlapSome") : t("roles.overlapClash")}
        </p>
      </Panel>
    </div>
  );
}

function StackedRoles({
  byBar,
  arrangement,
  leads,
}: {
  byBar: Record<Stem, number[]>;
  arrangement: Arrangement | null | undefined;
  leads: Roles["by_section"];
}) {
  const n = Math.max(...STEMS.map((s) => byBar[s]?.length ?? 0));
  if (!n) return <p className="muted">{t("roles.noBars")}</p>;
  const W = 720;
  const H = 300;
  const TOP = 22;
  const x = (i: number) => (i / n) * W;
  const y = (v: number) => TOP + (1 - v) * (H - TOP);

  // Stack in a fixed order: drums at the bottom (the floor), then bass, vocals, other.
  const acc = new Array<number>(n).fill(0);
  const layers = STEMS.map((s) => {
    const vals = byBar[s] ?? [];
    const lower = acc.slice();
    for (let i = 0; i < n; i++) acc[i] += vals[i] ?? 0;
    const upper = acc.slice();
    // Step shape: each bar is a flat segment.
    let d = "";
    for (let i = 0; i < n; i++) d += `${i === 0 ? "M" : "L"}${x(i)},${y(upper[i])} L${x(i + 1)},${y(upper[i])} `;
    for (let i = n - 1; i >= 0; i--) d += `L${x(i + 1)},${y(lower[i])} L${x(i)},${y(lower[i])} `;
    return { s, d: d + "Z" };
  });

  return (
    <div className="stacked">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="stacked__svg" role="img" aria-label={t("roles.stackedLabel")}>
        {layers.map((l) => (
          <path key={l.s} d={l.d} fill={STEM_COLOR[l.s]} opacity={0.82} />
        ))}
        {arrangement?.sections.map((sec) =>
          sec.start_bar > 0 ? <line key={sec.index} x1={x(sec.start_bar)} x2={x(sec.start_bar)} y1={0} y2={H} className="stacked__boundary" /> : null,
        )}
      </svg>
      {arrangement && (
        <div className="stacked__labels" aria-hidden="true">
          {arrangement.sections.map((sec) => {
            const lead = leads.find((l) => l.section_index === sec.index);
            return (
              <span
                key={sec.index}
                className={tier(sec.confidence) === "low" ? "stacked__label is-low" : "stacked__label"}
                style={{ left: `${(sec.start_bar / n) * 100}%`, width: `${((sec.end_bar - sec.start_bar) / n) * 100}%` }}
                title={lead ? t("roles.sectionLead", { section: sec.name, stem: STEM_NAME[lead.lead] }) : sec.name}
              >
                {sec.name}
              </span>
            );
          })}
        </div>
      )}
      <ul className="legend">
        {STEMS.map((s) => (
          <li key={s}>
            <span className="legend__sw" style={{ background: STEM_COLOR[s] }} />
            {STEM_NAME[s]}
          </li>
        ))}
      </ul>
    </div>
  );
}
