import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { PlayerSnapshot, Source } from "./StemPlayer";
import { StemPlayer } from "./StemPlayer";

/**
 * One StemPlayer per set of sources, created in an effect (safe under StrictMode) and destroyed when
 * the sources change or the page unmounts. Until it exists, a silent placeholder stands in.
 */
export function useStemPlayer(sources: Source[], duration: number): { player: StemPlayer; snap: PlayerSnapshot } {
  const key = sources.map((s) => `${s.id}=${s.url}`).join("|") + "@" + duration;
  const [placeholder] = useState(() => new StemPlayer([], duration));
  const [player, setPlayer] = useState<StemPlayer | null>(null);
  const srcRef = useRef(sources);
  srcRef.current = sources;

  useEffect(() => {
    const p = new StemPlayer(srcRef.current, duration);
    setPlayer(p);
    return () => {
      p.destroy();
      setPlayer(null);
    };
    // `key` captures sources + duration.
  }, [key, duration]);

  const active = player ?? placeholder;
  const snap = useSyncExternalStore(active.subscribe, active.getSnapshot);
  return { player: active, snap };
}

/** What the playhead loop needs from a player (StemPlayer and AbPlayer both fit). */
export interface PlayheadSource {
  readonly currentTime: number;
  subscribe(fn: () => void): () => void;
  getSnapshot(): { playing: boolean };
}

/**
 * Calls `onFrame(time)` on every animation frame while playing, and once after each seek or state
 * change. Components update their own DOM from it, so the page does not re-render at 60 fps.
 */
export function usePlayheadFrame(player: PlayheadSource, onFrame: (t: number) => void): void {
  const cb = useRef(onFrame);
  cb.current = onFrame;
  useEffect(() => {
    let raf = 0;
    const loop = () => {
      cb.current(player.currentTime);
      if (player.getSnapshot().playing) raf = requestAnimationFrame(loop);
    };
    const kick = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(loop);
    };
    kick();
    const unsub = player.subscribe(kick);
    return () => {
      cancelAnimationFrame(raf);
      unsub();
    };
  }, [player]);
}
