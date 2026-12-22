import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { MsgKey } from "../../i18n";
import { t, useLang } from "../../i18n";
import type { MouseEvent, PointerEvent } from "react";
import type { Note, Section } from "../../api/types";
import type { MixerStore } from "../../audio/mixer";
import { useMidiPreview } from "../../audio/useMidiPreview";
import { usePlayheadFrame } from "../../audio/usePlayer";
import type { TrackPlayer } from "../../audio/useTrackPlayer";
import { useElementWidth } from "../../hooks/useElementWidth";
import { num, pct } from "../../lib/format";
import type { RollKind } from "../../lib/notes";
import { firstNoteFrom, longestNote, pitchName } from "../../lib/notes";
import { barIndexAt } from "../../lib/timeline";
import { Icon } from "../common/Icon";
import { NotesTable, describeNotes } from "./NotesTable";
import type { Scene } from "./draw";
import { drawRoll, noteAt } from "./draw";
import { TOP, gridFor, layoutFor, positionOf } from "./geometry";

interface Props {
  kind: RollKind;
  /** Clean and sorted by start (lib/notes `cleanNotes`). */
  notes: Note[];
  track: TrackPlayer;
  mixer: MixerStore;
  barStarts: number[];
  sections: Section[] | undefined;
  timeSignature: string | undefined;
}

const STEM_TEXT: Record<RollKind, MsgKey> = { bass: "roll.bassStem", drums: "roll.drumsStem" };
/** Where the playhead lands after a page flip or a jump. */
const LEAD = 0.08;

/** Transcribed notes over the bar grid. Bass by pitch, drums in four lanes. */
export function PianoRoll({ kind, notes, track, mixer, barStarts, sections, timeSignature }: Props) {
  const { player, snap, duration } = track;
  const [scroller, width] = useElementWidth<HTMLDivElement>(600);
  const canvas = useRef<HTMLCanvasElement>(null);
  const head = useRef<HTMLDivElement>(null);
  const hintId = useId();

  const lang = useLang();
  // Lane names are in the current language.
  const layout = useMemo(() => layoutFor(kind, notes), [kind, notes, lang]);
  const grid = useMemo(() => gridFor(barStarts, sections, timeSignature), [barStarts, sections, timeSignature]);
  const longest = useMemo(() => longestNote(notes), [notes]);

  // ---------------------------------------------------------------- view: bars on screen and time at the left edge
  const allBars = Math.max(1, duration / grid.barLen);
  const [bars, setBars] = useState(() => (window.innerWidth < 900 ? 4 : 8));
  const shown = Math.min(bars, allBars);
  const pps = width / (shown * grid.barLen);
  const left = useRef(-1);
  if (left.current < 0) left.current = notes.length ? Math.max(0, barStarts[barIndexAt(barStarts, notes[0][0])] ?? notes[0][0]) : 0;

  const [hover, setHover] = useState<number | null>(null);
  const [empty, setEmpty] = useState(false);

  const scene = (): Omit<Scene, "hover"> => ({ notes, longest, layout, grid, pps, left: (scroller.current?.scrollLeft ?? 0) / pps });
  const placeHead = () => {
    if (head.current && scroller.current) head.current.style.transform = `translateX(${player.currentTime * pps - scroller.current.scrollLeft}px)`;
  };
  const paint = () => {
    if (!canvas.current) return;
    setEmpty(drawRoll(canvas.current, { ...scene(), hover }) === 0);
    placeHead();
  };
  const paintRef = useRef(paint);
  paintRef.current = paint;

  // A new zoom or width keeps the time at the left edge.
  useLayoutEffect(() => {
    if (scroller.current) scroller.current.scrollLeft = left.current * pps;
  }, [scroller, pps]);
  useLayoutEffect(() => paintRef.current(), [notes, layout, grid, pps, width, hover]);

  const raf = useRef(0);
  useEffect(() => () => cancelAnimationFrame(raf.current), []);
  const onScroll = () => {
    if (scroller.current) left.current = scroller.current.scrollLeft / pps;
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => paintRef.current());
  };

  /** Zooms keeping the time under `x` (px from the left edge) where it is. */
  const zoom = (next: number, x: number) => {
    const clamped = Math.max(1, Math.min(allBars, next));
    const nextPps = width / (clamped * grid.barLen);
    // Read the scroll itself: its event, which updates `left`, may still be on the way.
    left.current = Math.max(0, scene().left + x / pps - x / nextPps);
    setBars(clamped);
  };
  /** Buttons go to the next power of two, around the playhead when it is on screen. */
  const zoomStep = (dir: 1 | -1) => {
    const x = (player.currentTime - scene().left) * pps;
    const level = Math.log2(shown);
    zoom(2 ** (dir > 0 ? Math.floor(level + 0.01) + 1 : Math.ceil(level - 0.01) - 1), x >= 0 && x <= width ? x : width / 2);
  };
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const shownRef = useRef(shown);
  shownRef.current = shown;
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    // Native listener: React's wheel handler is passive and could not stop the browser's own zoom.
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      zoomRef.current(shownRef.current * Math.exp(Math.max(-60, Math.min(60, e.deltaY)) * 0.01), e.clientX - el.getBoundingClientRect().left);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [scroller]);

  const reveal = useCallback((t: number, scale: number, w: number) => {
    if (scroller.current) scroller.current.scrollLeft = t * scale - w * LEAD;
  }, [scroller]);

  // The view turns the page when the playhead leaves it, and goes to it on play and on jumps. If the user
  // scrolled away, the previous position was not on screen either, so the view stays where they left it.
  const last = useRef({ t: 0, playing: false });
  usePlayheadFrame(player, (t) => {
    const el = scroller.current;
    if (!el) return;
    const { playing } = player.getSnapshot();
    const visible = (at: number) => at * pps >= el.scrollLeft - 1 && at * pps <= el.scrollLeft + width;
    const prev = last.current;
    const jumped = playing ? t - prev.t > 0.5 || t < prev.t - 0.05 : t !== prev.t;
    if (!visible(t) && (jumped || (playing && (!prev.playing || visible(prev.t))))) reveal(t, pps, width);
    last.current = { t, playing };
    placeHead();
  });

  // ---------------------------------------------------------------- pointer
  const hitTest = (e: MouseEvent | PointerEvent) => {
    const r = canvas.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, note: noteAt(scene(), e.clientX - r.left, e.clientY - r.top) };
  };
  const onClick = (e: MouseEvent) => {
    const { x, note } = hitTest(e);
    setHover(note);
    player.seek(note !== null ? notes[note][0] : scene().left + x / pps);
  };

  const goToNote = () => {
    const i = firstNoteFrom(notes, scene().left);
    const note = notes[i] ?? notes[notes.length - 1];
    reveal(note[0], pps, width);
  };

  // ---------------------------------------------------------------- MIDI preview
  const [listening, setListening] = useState(false);
  const [volume, setVolume] = useState(0.8);
  useMidiPreview(player, notes, kind, listening && snap.playable, volume);
  const muted = useSyncExternalStore(mixer.subscribe, () => mixer.muted(kind));
  const toggleListening = () => {
    // Asking to listen while stopped starts the player: the notes only sound along with it.
    if (!listening && !snap.playing) void player.play();
    setListening((v) => !v);
  };

  const summary = useMemo(() => describeNotes(kind, notes), [kind, notes, lang]);

  return (
    <div className="roll">
      <div className="roll__bar">
        <button
          type="button"
          className={listening ? "btn btn--sm roll__listen roll__listen--on" : "btn btn--sm roll__listen"}
          aria-pressed={listening}
          aria-describedby={snap.playable ? undefined : hintId}
          disabled={!snap.playable}
          onClick={toggleListening}
          title={t("roll.listenTitle")}
        >
          <Icon name="midi" size={16} /> {t("roll.listen")}
        </button>
        {!snap.playable && (
          <span id={hintId} className="muted roll__hint">
            {t("roll.noAudio")}
          </span>
        )}
        {listening && snap.playable && (
          <>
            <label className="roll__volume">
              <span>{t("roll.volume")}</span>
              <input type="range" min={0} max={1.5} step={0.01} value={volume} onChange={(e) => setVolume(Number(e.target.value))} aria-valuetext={pct(volume)} />
            </label>
            {muted !== null && (
              <button type="button" className="btn btn--sm" aria-pressed={muted} onClick={() => mixer.toggleMute(kind)}>
                {t(muted ? "roll.unmuteStem" : "roll.muteStem", { stem: t(STEM_TEXT[kind]) })}
              </button>
            )}
          </>
        )}
        <div className="roll__zoom" role="group" aria-label={t("roll.zoom")}>
          <button type="button" className="btn btn--sm btn--icon" onClick={() => zoomStep(1)} disabled={shown >= allBars} aria-label={t("roll.zoomOut")} title={t("roll.zoomOutTitle")}>
            <Icon name="minus" size={16} />
          </button>
          <span className="readout roll__span" aria-live="polite">
            {shown >= allBars ? t("roll.all") : t("roll.bars", { n: shown < 1.5 ? 1 : Math.round(shown) })}
          </span>
          <button type="button" className="btn btn--sm btn--icon" onClick={() => zoomStep(-1)} disabled={shown <= 1} aria-label={t("roll.zoomIn")} title={t("roll.zoomInTitle")}>
            <Icon name="plus" size={16} />
          </button>
        </div>
      </div>

      <div className="roll__frame">
        <div className="roll__gutter" aria-hidden="true" style={{ paddingTop: TOP }}>
          {layout.rows.map((r) => (
            <span key={r.key} className={["roll__key", `roll__key--${kind}`, r.shaded && "roll__key--shaded"].filter(Boolean).join(" ")} style={{ height: layout.rowH, ["--c" as string]: r.color }}>
              {r.label}
            </span>
          ))}
        </div>
        <div ref={scroller} className="roll__scroll" role="group" tabIndex={0} aria-label={t("roll.scroll")} onScroll={onScroll}>
          <div style={{ width: Math.max(width, duration * pps) }}>
            <div className="roll__view" style={{ width, height: layout.height }}>
              <canvas
                ref={canvas}
                className="roll__canvas"
                role="img"
                aria-label={summary}
                onClick={onClick}
                onPointerMove={(e) => setHover(hitTest(e).note)}
                onPointerLeave={() => setHover(null)}
              />
              <div ref={head} className="roll__head" aria-hidden="true" />
              {hover !== null && notes[hover] && <Tip scene={scene()} width={width} index={hover} />}
              {empty && (
                <p className="roll__empty">
                  {t("roll.nothingHere")}{" "}
                  <button type="button" className="linkbtn" onClick={goToNote}>
                    {t("roll.goToNotes")}
                  </button>
                </p>
              )}
            </div>
          </div>
        </div>
      </div>

      <p className="panel__foot muted">
        {t("roll.clickHint")} {kind === "bass" ? t("roll.bassFoot") : t("roll.drumsFoot")}
      </p>
      <NotesTable kind={kind} notes={notes} sections={sections} />
    </div>
  );
}

function Tip({ scene, width, index }: { scene: Omit<Scene, "hover">; width: number; index: number }) {
  const { layout, grid, pps } = scene;
  const [start, dur, pitch, velocity] = scene.notes[index];
  const row = layout.rowOf(pitch);
  const position = positionOf(grid, start);
  const x = Math.max(4, Math.min(width - 190, (start - scene.left) * pps));
  const above = TOP + row * layout.rowH - 48;
  return (
    <div className="roll__tip" style={{ left: x, top: above >= 0 ? above : TOP + (row + 1) * layout.rowH + 4 }} aria-hidden="true">
      <strong>{layout.kind === "bass" ? pitchName(pitch) : layout.rows[row].label}</strong>
      <span className="readout">velocity {velocity}</span>
      <span className="readout roll__tip-pos">
        {position ? t("roll.barPos", { pos: position }) : t("roll.beforeBarOne")}
        {layout.kind === "bass" && ` · ${num(dur * 1000, 0)} ms`}
      </span>
    </div>
  );
}
