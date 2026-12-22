import type { ReactNode } from "react";
import type { GrooveReport, PatternReport, PocketReport, VoiceGroup } from "../../api/types";
import { tier } from "../../lib/confidence";
import { hz, ms, num, pct, pctValue } from "../../lib/format";
import { INSTRUMENT_NAME, PLACEMENT_NAME, POCKET_ROLE_NAME, POCKET_ROLE_HINT, SWING_SOURCE_NAME, TIMING_NAME } from "../../lib/vocab";
import { useElementWidth } from "../../hooks/useElementWidth";
import { ConfDots, MeasuredValue } from "../common/Confidence";
import { Review } from "../qa/Review";
import { t } from "../../i18n";
import { MissingSection, Panel, Stat, hedged } from "./shared";

interface Props {
  groove: GrooveReport | null | undefined;
  patterns: PatternReport | null | undefined;
  pocket: PocketReport | null | undefined;
  voices: VoiceGroup[] | undefined;
  skipped: Record<string, string>;
  /** The piano roll panel. */
  roll: ReactNode;
}


export function GroovePanel({ groove, patterns, pocket, voices, skipped, roll }: Props) {
  return (
    <div className="grid grid--groove">
      {groove ? (
        <>
          <Panel title={t("groove.swingTiming")} className="span-4">
            <div className="stats">
              <Stat
                label={`${t("groove.swing16")}${groove.swing_source ? ` (${SWING_SOURCE_NAME[groove.swing_source] ?? groove.swing_source})` : ""}`}
                m={groove.swing_16 ?? undefined}
                claim={groove.swing_16 ? "groove.swing_16" : undefined}
                hint={groove.swing_16 ? undefined : t("groove.noSwing")}
              >
                <span className="readout">{groove.swing_16 ? pctValue(groove.swing_16.value) : "–"}</span>
              </Stat>
              <Stat label={t("groove.swing8")} m={groove.swing_8 ?? undefined} hint={groove.swing_8 ? undefined : t("groove.noSwing")}>
                <span className="readout">{groove.swing_8 ? pctValue(groove.swing_8.value) : "–"}</span>
              </Stat>
              <Stat label={t("groove.humanization")} m={groove.humanization_ms}>
                <span className="readout">{ms(groove.humanization_ms.value, 1, false)}</span>
              </Stat>
              <Stat label={t("groove.timingStyle")} m={groove.timing_style}>
                {TIMING_NAME[groove.timing_style.value] ?? groove.timing_style.value}
              </Stat>
            </div>
            <p className="panel__foot muted">{t("groove.swingFoot")}</p>
          </Panel>
          <Panel
            title={t("groove.whereTitle")}
            lead={t("groove.whereLead")}
            className="span-8"
          >
            <OffsetChart groove={groove} />
          </Panel>
        </>
      ) : (
        <Panel title={t("groove.title")} className="span-12">
          <MissingSection what={t("groove.missing")} reason={skipped.groove} />
        </Panel>
      )}

      {patterns ? (
        <>
          <Panel
            title={t("groove.dominant")}
            lead={
              patterns.description
                ? t("groove.dominantLead", {
                    description: patterns.description,
                    cell: patterns.steps_per_beat === 3 ? t("groove.cellTriplet") : t("groove.cellSixteenth"),
                  })
                : t("groove.dominantLeadPlain")
            }
            className="span-7"
          >
            <StepGrid dominant={patterns.dominant} perBeat={patterns.steps_per_beat ?? 4} />
            <p className="panel__foot muted">
              {t("groove.activeBars", { n: patterns.active_bars })}
              {patterns.variation_bars.length ? t("groove.variationBars", { n: patterns.variation_bars.length }) : ""}
              {patterns.hat_rolls.count ? t("groove.hatRolls", { n: patterns.hat_rolls.count, subs: patterns.hat_rolls.subdivisions.join(", ") }) : ""}.
            </p>
          </Panel>
          <Panel title={t("groove.closest")} className="span-5">
            <PatternMatches patterns={patterns} />
          </Panel>
        </>
      ) : (
        <Panel title={t("groove.pattern")} className="span-12">
          <MissingSection what={t("groove.patternMissing")} reason={skipped.patterns} />
        </Panel>
      )}

      {roll}

      {voices && voices.length > 0 && (
        <Panel
          title={t("groove.voicesTitle")}
          lead={t("groove.voicesLead")}
          className="span-7"
        >
          <VoicesTable voices={voices} />
          <p className="panel__foot review-line">
            <span className="muted">{t("groove.voicesAsk")}</span> <Review claim="voices.snare" />
          </p>
        </Panel>
      )}

      {pocket ? (
        <Panel title={t("groove.pocketTitle")} className={voices?.length ? "span-5" : "span-12"}>
          <PocketCard pocket={pocket} />
        </Panel>
      ) : (
        <Panel title={t("groove.pocketTitle")} className="span-5">
          <MissingSection what={t("groove.pocketMissing")} reason={skipped.pocket} />
        </Panel>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- offsets vs kick

const ORDER = ["kick", "snare", "hihat", "perc"];

function OffsetChart({ groove }: { groove: GrooveReport }) {
  const [box, width] = useElementWidth<HTMLDivElement>(560);
  const kick = groove.instruments.find((i) => i.instrument === "kick");
  const rows = [...groove.instruments]
    .sort((a, b) => ORDER.indexOf(a.instrument) - ORDER.indexOf(b.instrument))
    .map((inst) => {
      const rel = groove.relative_offsets_ms[`${inst.instrument}_vs_kick`];
      const offset = inst.instrument === "kick" ? 0 : rel ? rel.value : inst.offset_ms.value - (kick?.offset_ms.value ?? 0);
      const conf = rel ? rel.confidence : inst.offset_ms.confidence;
      return { inst, offset, conf };
    });
  const extent = Math.max(6, ...rows.map((r) => Math.abs(r.offset) + r.inst.jitter_ms)) * 1.2;
  const R = niceCeil(extent);
  const W = Math.max(320, width);
  const ROW = 34;
  const LEFT = 108;
  const H = rows.length * ROW + 30;
  const x = (v: number) => LEFT + ((v + R) / (2 * R)) * (W - LEFT - 12);
  const ticks = [-R, -R / 2, 0, R / 2, R];

  return (
    <div ref={box}>
    <svg className="offset-chart" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("groove.offsetLabel")}>
      {ticks.map((v) => (
        <g key={v}>
          <line x1={x(v)} x2={x(v)} y1={4} y2={H - 22} className={v === 0 ? "axis axis--zero" : "axis"} />
          <text x={x(v)} y={H - 6} textAnchor={v === R ? "end" : "middle"} className="tick-label">
            {v === 0 ? "kick" : `${num(v, Math.abs(v) < 2 ? 1 : 0, { signed: true })}${Math.abs(v) === R ? " ms" : ""}`}
          </text>
        </g>
      ))}
      {rows.map(({ inst, offset, conf }, i) => {
        const cy = 4 + i * ROW + ROW / 2;
        const low = tier(conf) === "low";
        const color = `var(--drum-${inst.instrument}, var(--stem-drums))`;
        return (
          <g key={inst.instrument} className={low ? "is-low" : undefined}>
            <text x={0} y={cy + 4} className="row-label">
              {INSTRUMENT_NAME[inst.instrument] ?? inst.instrument}
            </text>
            <line x1={x(-R)} x2={x(R)} y1={cy} y2={cy} className="row-line" />
            <line x1={x(offset - inst.jitter_ms)} x2={x(offset + inst.jitter_ms)} y1={cy} y2={cy} stroke={color} strokeWidth={3} strokeLinecap="round" opacity={0.55} />
            <line x1={x(offset - inst.jitter_ms)} x2={x(offset - inst.jitter_ms)} y1={cy - 5} y2={cy + 5} stroke={color} strokeWidth={1.5} opacity={0.55} />
            <line x1={x(offset + inst.jitter_ms)} x2={x(offset + inst.jitter_ms)} y1={cy - 5} y2={cy + 5} stroke={color} strokeWidth={1.5} opacity={0.55} />
            <circle cx={x(offset)} cy={cy} r={6.5} fill={color} stroke="var(--panel)" strokeWidth={2} />
            <title>
              {t("groove.offsetTitle", {
                inst: INSTRUMENT_NAME[inst.instrument] ?? inst.instrument,
                offset: ms(offset),
                jitter: num(inst.jitter_ms, 1),
                placement: PLACEMENT_NAME[inst.placement] ?? inst.placement,
                n: inst.hits,
                low: low ? t("groove.lowSuffix") : "",
              })}
            </title>
            <text x={W - 4} y={cy - 9} textAnchor="end" className="value-label">
              {inst.instrument === "kick" ? t("groove.reference") : ms(offset)}
            </text>
          </g>
        );
      })}
    </svg>
    </div>
  );
}

function niceCeil(v: number): number {
  for (const n of [5, 10, 15, 20, 30, 40, 60, 80, 100]) if (v <= n) return n;
  return Math.ceil(v / 50) * 50;
}

// ---------------------------------------------------------------- step sequencer grid

const PARTS: Record<number, string[]> = { 3: ["", "t", "l"], 4: ["", "e", "&", "a"] };

function StepGrid({ dominant, perBeat }: { dominant: Record<string, number[]>; perBeat: number }) {
  const steps = Math.max(...Object.values(dominant).map((v) => v.length), 0);
  const labels = Array.from({ length: steps }, (_, i) => (i % perBeat ? PARTS[perBeat][i % perBeat] : String(i / perBeat + 1)));
  const rows = ORDER.filter((k) => dominant[k]).concat(Object.keys(dominant).filter((k) => !ORDER.includes(k)));
  return (
    <div className="steps" role="table" aria-label={t("groove.stepsLabel", { n: steps })} style={{ ["--steps" as string]: String(steps) }}>
      <div className="steps__row steps__row--head" role="row">
        <span className="steps__name" role="columnheader">
          <span className="visually-hidden">{t("groove.instrument")}</span>
        </span>
        {labels.map((l, i) => (
          <span key={i} role="columnheader" className={i % perBeat === 0 ? "steps__head steps__head--beat" : "steps__head"}>
            {l}
          </span>
        ))}
      </div>
      {rows.map((k) => (
        <div key={k} className="steps__row" role="row" style={{ ["--cell" as string]: `var(--drum-${k}, var(--stem-drums))` }}>
          <span className="steps__name" role="rowheader">
            {INSTRUMENT_NAME[k] ?? k}
          </span>
          {dominant[k].map((v, i) => (
            <span
              key={i}
              role="cell"
              className={["steps__cell", i % perBeat === 0 && "steps__cell--beat", v >= 0.6 && "steps__cell--on"].filter(Boolean).join(" ")}
              style={{ ["--v" as string]: String(Math.min(1, v)) }}
              title={t("groove.stepTitle", { inst: INSTRUMENT_NAME[k] ?? k, step: i + 1, pct: pct(v) })}
            >
              <span className="visually-hidden">{pct(v)}</span>
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- voices

const NOISY = -0.45;
const TONAL = -0.8;
function character(flatness: number): string {
  if (flatness > NOISY) return t("groove.noisy");
  if (flatness > TONAL) return t("groove.mixed");
  return t("groove.tonal");
}

function VoicesTable({ voices }: { voices: VoiceGroup[] }) {
  const total = voices.reduce((a, v) => a + v.hits, 0) || 1;
  const shown = voices.filter((v) => v.hits / total >= 0.02);
  const hidden = voices.length - shown.length;
  return (
    <>
      <div className="table-scroll" role="region" aria-label={t("groove.voicesTable")} tabIndex={0}>
      <table className="table voices">
        <thead>
          <tr>
            <th scope="col">{t("groove.colRole")}</th>
            <th scope="col" className="num">{t("groove.colHits")}</th>
            <th scope="col" className="num">{t("groove.colBrightness")}</th>
            <th scope="col">{t("groove.colCharacter")}</th>
            <th scope="col">{t("groove.colPattern")}</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((v, i) => (
            <tr key={i} className={v.role === "snare" ? "is-key" : undefined}>
              <td>{v.role === "snare" ? <strong>{t("groove.snareClap")}</strong> : t("groove.percussion")}</td>
              <td className="num readout">{v.hits}</td>
              <td className="num readout">{hz(v.centroid_hz)}</td>
              <td className="muted">{character(v.noisiness)}</td>
              <td>
                <MiniPattern occ={v.occupancy} snare={v.role === "snare"} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {hidden > 0 && <p className="panel__foot muted">{t("groove.hiddenGroups", { n: hidden })}</p>}
    </>
  );
}

function MiniPattern({ occ, snare }: { occ: number[]; snare: boolean }) {
  return (
    <span className={snare ? "mini mini--snare" : "mini"} role="img" aria-label={t("groove.miniPattern", { pattern: occ.map((o) => (o >= 0.3 ? "x" : "·")).join("") })}>
      {occ.map((o, i) => (
        <span key={i} className={i % 4 === 0 ? "mini__c mini__c--beat" : "mini__c"} style={{ ["--v" as string]: String(Math.min(1, o)) }} />
      ))}
    </span>
  );
}

// ---------------------------------------------------------------- pattern matches

function PatternMatches({ patterns }: { patterns: PatternReport }) {
  const { best } = patterns;
  const bestTier = best ? tier(best.confidence) : "low";
  return (
    <>
      <ol className="matches">
        {patterns.matches.map((m, i) => (
          <li key={m.key} className={i === 0 ? "matches__item matches__item--best" : "matches__item"}>
            <div className="matches__top">
              <span className="matches__label">{m.label}</span>
              <span className="matches__score readout">{pct(m.score)}</span>
            </div>
            <div className="matches__bar">
              <div style={{ transform: `scaleX(${m.score})` }} />
            </div>
            <span className="matches__family muted">{m.family}</span>
          </li>
        ))}
      </ol>
      <p className="panel__foot muted">
        {!best ? t("groove.noMatch") : bestTier === "low" ? t("groove.weakMatch") : null}
        {bestTier !== "low" && best && patterns.matches[0] ? `${hedged(best.confidence, t("groove.itIs", { label: patterns.matches[0].label }))}.` : null}{" "}
        {best && <ConfDots c={best.confidence} />}
      </p>
    </>
  );
}

// ---------------------------------------------------------------- pocket

function PocketCard({ pocket }: { pocket: PocketReport }) {
  const role = pocket.role.value;
  return (
    <>
      <p className="pocket__role">
        <MeasuredValue m={pocket.role} hedgeMedium>
          <strong>{POCKET_ROLE_NAME[role] ?? role}</strong>
        </MeasuredValue>{" "}
        <ConfDots c={pocket.role.confidence} /> <Review claim="pocket.role" />
      </p>
      {POCKET_ROLE_HINT[role] && <p className="muted pocket__hint">{POCKET_ROLE_HINT[role]}</p>}
      <div className="stats stats--3">
        <Stat label={t("groove.lockRatio")} m={pocket.lock_ratio}>
          <span className="readout">{pct(pocket.lock_ratio.value)}</span>
        </Stat>
        <Stat label={t("groove.offbeat")}>
          <span className="readout">{pct(pocket.offbeat_ratio)}</span>
        </Stat>
        <Stat
          label={t("groove.pocket")}
          m={pocket.pocket_ms ?? undefined}
          hint={!pocket.pocket_ms ? t("groove.noLock") : pocket.pocket_ms.value > 0 ? t("groove.bassBehind") : t("groove.bassAhead")}
        >
          <span className="readout">{pocket.pocket_ms ? ms(pocket.pocket_ms.value) : "–"}</span>
        </Stat>
      </div>
      <p className="panel__foot muted">{t("groove.bassOnsets", { n: pocket.bass_onsets })}</p>
    </>
  );
}
