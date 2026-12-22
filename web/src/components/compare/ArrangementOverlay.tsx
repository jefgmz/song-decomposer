import { useMemo, useRef, useState } from "react";
import type { PointerEvent } from "react";
import type { Comparison, CompareSide } from "../../api/types";
import type { AbPlayer, Side } from "../../audio/AbPlayer";
import { usePlayheadFrame } from "../../audio/usePlayer";
import { barPosition } from "../../lib/compare";
import { tier } from "../../lib/confidence";
import { bpm, pct, time } from "../../lib/format";
import { SECTION_COLOR, sectionClass } from "../../lib/vocab";
import { Summary } from "../analysis/shared";
import { SIDES, SIDE_COLOR, SIDE_NAME } from "./sides";
import { t } from "../../i18n";

/** Both arrangements on one bar axis: sections and energy of each track, with its own playhead. */
export function ArrangementOverlay({ cmp, player }: { cmp: Comparison; player: AbPlayer }) {
  const bars = Math.max(1, ...SIDES.map((s) => Math.max(cmp[s].total_bars, cmp[s].energy_curve.length)));
  const [hover, setHover] = useState<number | null>(null);
  const plot = useRef<HTMLDivElement>(null);
  const hasData = SIDES.some((s) => cmp[s].sections.length > 0 || cmp[s].energy_curve.length > 0);
  const every = bars > 320 ? 64 : bars > 128 ? 32 : 16;
  const ticks = Array.from({ length: Math.ceil(bars / every) }, (_, i) => i * every);

  if (!hasData) return <p className="muted">{t("ov.none")}</p>;

  const onMove = (e: PointerEvent) => {
    const r = plot.current?.getBoundingClientRect();
    if (!r) return;
    const bar = Math.floor(((e.clientX - r.left) / r.width) * bars);
    setHover(bar >= 0 && bar < bars ? bar : null);
  };
  const energyAt = (s: Side, bar: number) => {
    const v = cmp[s].energy_curve[bar];
    return v === undefined ? t("ov.noData") : pct(v);
  };

  return (
    <>
      <Summary lines={cmp.arrangement.summary} />
      <div className="overlay" ref={plot} onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {SIDES.map((s) => (
          <Lane key={s} side={s} data={cmp[s]} bars={bars} player={player} />
        ))}
        <div className="overlay__ruler" aria-hidden="true">
          {ticks.map((b) => (
            <span key={b} className="readout" style={{ left: `${(b / bars) * 100}%` }}>
              {b + 1}
            </span>
          ))}
        </div>
        {hover !== null && <span className="overlay__cursor" style={{ left: `${((hover + 0.5) / bars) * 100}%` }} aria-hidden="true" />}
      </div>
      <p className="panel__foot muted">
        {hover === null
          ? t("ov.foot")
          : t("ov.hover", { bar: hover + 1, a: energyAt("a", hover), b: energyAt("b", hover) })}
      </p>
    </>
  );
}

function Lane({ side, data, bars, player }: { side: Side; data: CompareSide; bars: number; player: AbPlayer }) {
  const head = useRef<HTMLSpanElement>(null);
  const scrub = useRef<HTMLInputElement>(null);
  usePlayheadFrame(player, () => {
    const at = player.time(side);
    if (head.current) head.current.style.left = `${(barPosition(data, at) / bars) * 100}%`;
    if (scrub.current) {
      scrub.current.value = String(Math.round(at));
      scrub.current.setAttribute("aria-valuetext", time(at));
    }
  });
  const paths = useMemo(() => energyPaths(data.energy_curve), [data.energy_curve]);
  const n = data.energy_curve.length;
  return (
    <div className="overlay__lane" style={{ ["--c" as string]: SIDE_COLOR[side] }}>
      <p className="overlay__name">
        <span className="legend__sw" style={{ background: SIDE_COLOR[side] }} aria-hidden="true" />
        <strong>{SIDE_NAME[side]}</strong>
        <span className="muted">
          {t("ov.bars", { n: data.total_bars })}
          {data.bpm != null ? `, ${bpm(data.bpm)}` : ""}
        </span>
        <input
          ref={scrub}
          type="range"
          className="overlay__scrub"
          min={0}
          max={Math.round(data.duration_s)}
          step={1}
          defaultValue={0}
          onChange={(e) => player.seek({ [side]: Number(e.target.value) })}
          aria-label={t("ov.position", { side: side === "a" ? t("ov.yourTrack") : t("ov.theRef") })}
        />
      </p>
      <div className="overlay__track">
        {data.sections.length > 0 ? (
          <div className="overlay__sections">
            {data.sections.map((s) => (
              <button
                type="button"
                key={s.index}
                className={sectionClass(s)}
                style={{
                  left: `${(s.start_bar / bars) * 100}%`,
                  width: `${((s.end_bar - s.start_bar) / bars) * 100}%`,
                  ["--sec" as string]: SECTION_COLOR[s.label],
                }}
                onClick={() => {
                  player.seek({ [side]: s.start_s });
                  player.switchTo(side);
                }}
                title={
                  t("tl.sectionTitle", { name: s.name, from: s.start_bar + 1, to: s.end_bar, n: s.end_bar - s.start_bar, pct: pct(s.energy) }) +
                  (tier(s.confidence) === "low" ? t("tl.lowSuffix") : "")
                }
                aria-label={t("ov.goTo", { side: SIDE_NAME[side], name: s.name, time: time(s.start_s), n: s.end_bar - s.start_bar })}
              >
                <span className="tl__section-name">{s.name}</span>
              </button>
            ))}
          </div>
        ) : (
          <p className="overlay__none muted">{t("ov.noSections")}</p>
        )}
        {n > 0 && (
          <svg className="overlay__energy" viewBox={`0 0 ${n} 1`} preserveAspectRatio="none" style={{ width: `${(n / bars) * 100}%` }} role="img" aria-label={t("ov.energyLabel", { side: SIDE_NAME[side] })}>
            <path d={paths.area} fill={SIDE_COLOR[side]} opacity={0.22} />
            <path d={paths.line} fill="none" stroke={SIDE_COLOR[side]} strokeWidth={2} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </svg>
        )}
        <span ref={head} className="overlay__head" aria-hidden="true" />
      </div>
    </div>
  );
}

/** One point per bar, at the bar's center, in a (bars × 1) box. */
function energyPaths(curve: number[]): { line: string; area: string } {
  const y = (v: number) => (0.97 - 0.92 * Math.max(0, Math.min(1, v))).toFixed(3);
  const pts = curve.map((v, i) => `${i + 0.5},${y(v)}`);
  const line = pts.length ? `M${pts.join(" L")}` : "";
  return { line, area: pts.length ? `${line} L${curve.length - 0.5},1 L0.5,1 Z` : "" };
}
