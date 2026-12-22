import { useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { api } from "../../api";
import type { SongReport } from "../../api/types";
import { STEMS } from "../../api/types";
import type { Channel, MixerStore } from "../../audio/mixer";
import type { TrackPlayer } from "../../audio/useTrackPlayer";
import { usePlayheadFrame } from "../../audio/usePlayer";
import { isTyping } from "../../lib/dom";
import { time } from "../../lib/format";
import { shapeOf } from "../../lib/shape";
import { barIndexAt, sectionAt } from "../../lib/timeline";
import { STEM_COLOR, STEM_NAME, STEM_SHORT } from "../../lib/vocab";
import { t } from "../../i18n";
import { Icon } from "../common/Icon";
import { SongShape } from "../shape/SongShape";

interface Props {
  track: TrackPlayer;
  report: SongReport;
  barStarts: number[];
  mixer: MixerStore;
  channels: Channel[];
}

/** Always at the bottom: play, where you are, and which stems sound. */
export function PlayerBar({ track, report, barStarts, mixer, channels }: Props) {
  const { player, snap, sources, duration } = track;
  const shape = useMemo(() => shapeOf(report), [report]);
  const head = useRef<HTMLSpanElement>(null);
  const dragging = useRef(false);

  usePlayheadFrame(player, (t) => {
    if (head.current) head.current.style.left = `${duration > 0 ? (t / duration) * 100 : 0}%`;
  });

  // Space = play / pause, unless typing or on a control that uses it.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat || isTyping(e.target)) return;
      if (e.target instanceof HTMLElement && e.target.closest("button, a, input, summary, [role=menuitem], [role=tab]")) return;
      e.preventDefault();
      player.toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [player]);

  const seek = (e: PointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    player.seek(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * duration);
  };

  const problem = !snap.playable
    ? api.mock
      ? t("player.mockNoAudio")
      : snap.load === "error"
        ? t("player.loadError")
        : t("player.noAudio")
    : snap.failed.length
      ? t("player.failed", { stems: snap.failed.map((s) => (STEM_NAME as Record<string, string>)[s] ?? s).join(", ") })
      : null;
  const stems = STEMS.filter((s) => sources.some((x) => x.id === s));

  return (
    <section className="bar" aria-label={t("player.label")}>
      <PlayButton track={track} className="bar__play" />
      <Clock player={player} duration={duration} starts={barStarts} report={report} />
      {problem ? (
        <span className="bar__problem" role="status">
          {problem}
        </span>
      ) : (
        <div
          className="bar__map"
          onPointerDown={(e) => {
            dragging.current = true;
            e.currentTarget.setPointerCapture(e.pointerId);
            seek(e);
          }}
          onPointerMove={(e) => dragging.current && seek(e)}
          onPointerUp={() => (dragging.current = false)}
          onPointerCancel={() => (dragging.current = false)}
        >
          {/* The keyboard slider is the arrangement above; this one is for the pointer. */}
          {shape ? <SongShape shape={shape} /> : <span className="bar__line" />}
          <span ref={head} className="bar__head" aria-hidden="true" />
        </div>
      )}
      {stems.length > 0 && (
        <div className="bar__stems" role="group" aria-label={t("player.whichStems")}>
          {stems.map((s) => {
            const c = channels.find((x) => x.id === s);
            const soloed = channels.some((x) => x.solo);
            const on = !!c && (soloed ? c.solo : !c.mute);
            return (
              <button
                key={s}
                type="button"
                className={on ? "stemtoggle stemtoggle--on" : "stemtoggle"}
                aria-pressed={on}
                aria-label={STEM_NAME[s]}
                style={{ ["--strip" as string]: STEM_COLOR[s] }}
                title={on ? t("player.mute", { stem: STEM_NAME[s] }) : t("player.unmute", { stem: STEM_NAME[s] })}
                onClick={() =>
                  // With a solo active the toggles act on it, so what they show is always what sounds.
                  mixer.set(channels.map((x) => (x.id === s ? (soloed ? { ...x, solo: !x.solo, mute: false } : { ...x, mute: !x.mute }) : x)))
                }
              >
                {STEM_SHORT[s]}
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

export function PlayButton({ track, className }: { track: TrackPlayer; className?: string }) {
  const { player, snap } = track;
  const label = snap.playing ? t("player.pause") : t("player.play");
  return (
    <button
      type="button"
      className={className ? `play ${className}` : "play"}
      onClick={() => player.toggle()}
      disabled={!snap.playable}
      aria-label={label}
      aria-busy={snap.playable && snap.load === "loading" ? true : undefined}
      title={t("player.spaceHint", { label })}
    >
      <Icon name={snap.playing ? "pause" : "play"} size={20} />
    </button>
  );
}

/** Time, bar and current section, updated from the playhead without re-rendering the page. */
function Clock({ player, duration, starts, report }: { player: TrackPlayer["player"]; duration: number; starts: number[]; report: SongReport }) {
  const now = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ bar: number; section: number }>({ bar: -1, section: -1 });
  usePlayheadFrame(player, (t) => {
    if (now.current) now.current.textContent = time(t);
    // Bar 1 may start a few milliseconds into the file.
    const bar = barIndexAt(starts, t + 0.06);
    const section = sectionAt(report.arrangement?.sections, t + 0.06)?.index ?? -1;
    setPos((p) => (p.bar === bar && p.section === section ? p : { bar, section }));
  });
  const sec = report.arrangement?.sections.find((s) => s.index === pos.section);
  return (
    <div className="clock">
      <span className="clock__time">
        <span ref={now}>0:00</span> <span className="clock__total">/ {time(duration)}</span>
      </span>
      <span className="clock__where">
        {pos.bar >= 0 ? t("player.bar", { bar: pos.bar + 1 }) : " "}
        {sec ? `, ${sec.name}` : ""}
      </span>
    </div>
  );
}
