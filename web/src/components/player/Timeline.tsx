import { useMemo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { Arrangement, Peaks, Section, Stem } from "../../api/types";
import { STEMS } from "../../api/types";
import type { Channel, MixerStore } from "../../audio/mixer";
import { effectiveGain } from "../../audio/mixer";
import type { StemPlayer } from "../../audio/StemPlayer";
import { useCanvasDraw } from "../../hooks/useCanvasDraw";
import { usePlayheadFrame } from "../../audio/usePlayer";
import { pct, time } from "../../lib/format";
import { barIndexAt, sectionAt } from "../../lib/timeline";
import { SECTION_COLOR, STEM_COLOR, STEM_NAME, TRANSITION_NAME, sectionClass } from "../../lib/vocab";
import { tier } from "../../lib/confidence";
import { t, useLang } from "../../i18n";
import type { LaneData } from "./canvas";
import { drawLane, drawWaveform, lanesFromBars } from "./canvas";
import { StemHead } from "./StemHead";

interface Props {
  player: StemPlayer;
  duration: number;
  peaks: Peaks | null;
  arrangement: Arrangement | null | undefined;
  barStarts: number[];
  mixer: MixerStore;
  channels: Channel[];
  playable: boolean;
}

interface Row {
  id: Stem | "mix";
  name: string;
  color: string;
  /** Null for a stem that is known from the arrangement but has no audio of its own. */
  channel: Channel | null;
  wave: number[] | undefined;
  lane: LaneData | null;
}

/** The arrangement, as in a DAW: sections, what changes, one track per stem, and the bar ruler. */
export function Timeline({ player, duration, peaks, arrangement, barStarts, mixer, channels, playable }: Props) {
  const contentRef = useRef<HTMLDivElement>(null);
  const playheadRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<{ x: number; t: number } | null>(null);
  const [now, setNow] = useState(0);
  const dragging = useRef(false);
  const sections = arrangement?.sections;
  const lang = useLang();

  usePlayheadFrame(player, (at) => {
    const f = duration > 0 ? at / duration : 0;
    if (playheadRef.current) playheadRef.current.style.left = `${f * 100}%`;
    // Coarse state for aria-valuenow / labels: once per second is enough.
    setNow((prev) => (Math.floor(prev) === Math.floor(at) ? prev : at));
  });

  const rows = useMemo<Row[]>(() => {
    const channel = (id: string) => channels.find((c) => c.id === id) ?? null;
    const out: Row[] = [];
    if (channel("mix") || !STEMS.some((s) => peaks?.stems[s]))
      out.push({ id: "mix", name: t("tl.mix"), color: "var(--stem-mix)", channel: channel("mix"), wave: peaks?.stems.mix, lane: null });
    for (const s of STEMS) {
      const wave = peaks?.stems[s];
      const lane = !wave && arrangement?.bars.length ? lanesFromBars(arrangement.bars, s) : null;
      if (wave || lane) out.push({ id: s, name: STEM_NAME[s], color: STEM_COLOR[s], channel: channel(s), wave, lane });
    }
    return out;
    // Names are in the current language.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [arrangement, peaks, channels, lang]);

  const timeAt = (clientX: number) => {
    const el = contentRef.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const f = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
    return { t: f * duration, x: clientX - r.left };
  };

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button")) return;
    dragging.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    const p = timeAt(e.clientX);
    if (p) player.seek(p.t);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const p = timeAt(e.clientX);
    if (!p) return;
    setHover(p);
    if (dragging.current) player.seek(p.t);
  };

  const barLen = barStarts.length > 1 ? barStarts[1] - barStarts[0] : 2;
  const onKey = (e: KeyboardEvent) => {
    const at = player.currentTime;
    const phrase = (arrangement?.phrase_bars ?? 8) * barLen;
    const map: Record<string, number> = {
      ArrowRight: at + barLen,
      ArrowLeft: at - barLen,
      PageDown: at + phrase,
      PageUp: at - phrase,
      Home: 0,
      End: duration,
    };
    if (e.key in map) {
      e.preventDefault();
      player.seek(map[e.key]);
    }
  };

  const bar = barIndexAt(barStarts, now);
  const sec = sectionAt(sections, now);
  const hoverBar = hover ? barIndexAt(barStarts, hover.t) : -1;
  const hoverSec = hover ? sectionAt(sections, hover.t) : null;

  return (
    <div className="tl">
      <div className="tl__heads">
        {sections?.length ? <span className="tl__label tl__label--sections">{t("tl.sections")}</span> : null}
        {arrangement?.transitions.length ? <span className="tl__label tl__label--marks">{t("tl.changes")}</span> : null}
        {rows.map((r) =>
          r.channel ? (
            <StemHead
              key={r.id}
              name={r.name}
              color={r.color}
              channel={r.channel}
              channels={channels}
              mixer={mixer}
              player={player}
              peaks={r.wave}
              sr={peaks?.sr_peaks ?? 100}
              disabled={!playable}
            />
          ) : (
            <span key={r.id} className="head head--plain" style={{ ["--strip" as string]: r.color }}>
              <span className="head__meter" aria-hidden="true" />
              <span className="head__name">{r.name}</span>
            </span>
          ),
        )}
        <span className="tl__label tl__label--ruler">{t("tl.ruler")}</span>
      </div>

      <div
        ref={contentRef}
        className="tl__content"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={() => (dragging.current = false)}
        onPointerCancel={() => (dragging.current = false)}
        onPointerLeave={() => !dragging.current && setHover(null)}
      >
        {/* A sibling of the section and marker buttons: children of a slider are hidden from assistive tech. */}
        <div
          className="tl__slider"
          role="slider"
          tabIndex={0}
          aria-label={t("tl.position")}
          aria-valuemin={0}
          aria-valuemax={Math.round(duration)}
          aria-valuenow={Math.round(now)}
          aria-valuetext={`${time(now)}${bar >= 0 ? t("tl.barSuffix", { bar: bar + 1 }) : ""}${sec ? `, ${sec.name}` : ""}`}
          onKeyDown={onKey}
        />
        {sections?.length ? (
          <div className="tl__sections">
            {sections.map((s) => (
              <button
                type="button"
                key={s.index}
                className={sectionClass(s)}
                style={{
                  left: `${(s.start_s / duration) * 100}%`,
                  width: `${((s.end_s - s.start_s) / duration) * 100}%`,
                  ["--sec" as string]: SECTION_COLOR[s.label],
                }}
                onClick={() => player.seek(s.start_s)}
                title={
                  t("tl.sectionTitle", { name: s.name, from: s.start_bar + 1, to: s.end_bar, n: s.end_bar - s.start_bar, pct: pct(s.energy) }) +
                  (tier(s.confidence) === "low" ? t("tl.lowSuffix") : "")
                }
                aria-label={t("tl.goTo", { name: s.name, time: time(s.start_s) })}
              >
                <span className="tl__section-name">{s.name}</span>
              </button>
            ))}
            {sections.flatMap((s) =>
              (s.variations ?? []).map((b) => {
                const at = arrangement?.bars[b]?.start_s;
                return at != null && at > s.start_s && at < s.end_s ? (
                  <span key={`v${s.index}-${b}`} className="tl__variation" style={{ left: `${(at / duration) * 100}%` }} aria-hidden="true" />
                ) : null;
              }),
            )}
          </div>
        ) : null}

        {arrangement?.transitions.length ? (
          <div className="tl__marks">
            {arrangement.transitions.map((tr, i) => (
              <button
                type="button"
                key={i}
                className={`tl__marker tl__marker--${tier(tr.confidence)}`}
                style={{ left: `${(tr.time_s / duration) * 100}%` }}
                onClick={() => player.seek(tr.time_s)}
                aria-label={t("tl.transitionLabel", { kind: TRANSITION_NAME[tr.kind], bar: tr.bar + 1, description: tr.description })}
              >
                <span className={tr.time_s > duration * 0.75 ? "tl__tip tl__tip--left" : "tl__tip"} role="tooltip">
                  <strong>
                    {t("tl.transitionTip", { kind: TRANSITION_NAME[tr.kind], bar: tr.bar + 1 })}
                  </strong>
                  <span>{tr.description}</span>
                  {tier(tr.confidence) === "low" && <span>{t("tl.lowConfidence")}</span>}
                </span>
              </button>
            ))}
          </div>
        ) : null}

        {rows.map((r) => (
          <Track key={r.id} row={r} sr={peaks?.sr_peaks ?? 100} duration={duration} sections={sections} silent={!!r.channel && effectiveGain(r.channel, channels) === 0} />
        ))}

        <Ruler barStarts={barStarts} duration={duration} every={rulerEvery(barStarts.length, arrangement?.phrase_bars)} />

        <div ref={playheadRef} className="tl__playhead" aria-hidden="true" />
        {hover && (
          <div className="tl__hover" style={{ left: hover.x }} aria-hidden="true">
            <span className="tl__hover-label readout">
              {time(hover.t)}
              {hoverBar >= 0 && t("tl.barSuffix", { bar: hoverBar + 1 })}
              {hoverSec && `, ${hoverSec.name}`}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function rulerEvery(nBars: number, phrase?: number): number {
  const p = phrase && phrase > 0 ? phrase : 8;
  if (nBars <= 64) return p;
  return nBars > 160 ? p * 2 * (p < 8 ? 2 : 1) : p * 2;
}

function Track({ row, sr, duration, sections, silent }: { row: Row; sr: number; duration: number; sections: Section[] | undefined; silent: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useCanvasDraw(ref, () => {
    if (!ref.current) return;
    if (row.lane) drawLane(ref.current, row.lane, duration, row.color);
    else drawWaveform(ref.current, row.wave, sr, duration, row.color, sections);
  }, [row.lane, row.wave, row.color, sr, duration, sections]);
  return (
    <div className={silent ? "tl__track tl__track--silent" : "tl__track"}>
      <canvas ref={ref} className="tl__canvas" aria-hidden="true" />
      {!row.lane && !row.wave && <span className="tl__nowave">{t("tl.noWave")}</span>}
    </div>
  );
}

function Ruler({ barStarts, duration, every }: { barStarts: number[]; duration: number; every: number }) {
  if (!barStarts.length) return <div className="tl__ruler" />;
  return (
    <div className="tl__ruler" aria-hidden="true">
      {barStarts.map((at, i) =>
        i % every === 0 ? (
          <span key={i} className="tl__tick tl__tick--major" style={{ left: `${(at / duration) * 100}%` }}>
            <span className="readout">{i + 1}</span>
          </span>
        ) : i % Math.max(1, every / 4) === 0 ? (
          <span key={i} className="tl__tick" style={{ left: `${(at / duration) * 100}%` }} />
        ) : null,
      )}
    </div>
  );
}
