import { createContext, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import type { SongReport } from "../api/types";
import type { ClaimSpec } from "../lib/claims";
import { useLang } from "../i18n";
import { buildClaims } from "../lib/claims";
import type { AnnotationsSnapshot } from "./store";
import { AnnotationsStore } from "./store";

export interface QaContextValue {
  store: AnnotationsStore;
  claims: ClaimSpec[];
  byId: Map<string, ClaimSpec>;
  /** Seek and play from `t` seconds (the track's player). */
  listen: (t: number) => void;
  /** Review mode: every claim shows its ✓ ✗ ?. Off, the page is only the analysis. */
  reviewing: boolean;
  /** Turn review mode on and open the tab where a claim is, then run `then` with its element on screen. */
  reveal: (claim: string, then: (el: HTMLElement) => void) => void;
}

/** What the page adds to the context: which tab is open is its business. */
export type QaView = Pick<QaContextValue, "reviewing" | "reveal">;

export const QaContext = createContext<QaContextValue | null>(null);

/** Creates the annotations store of a track, loads it, and flushes pending edits when leaving. */
export function useAnnotations(jobId: string, report: SongReport, listen: (t: number) => void, onConflict: () => void): Omit<QaContextValue, keyof QaView> {
  const conflictRef = useLatest(onConflict);
  const [store] = useState(() => new AnnotationsStore(jobId, () => conflictRef.current()));
  const lang = useLang();
  // Labels are in the current language: rebuilt when it changes.
  const claims = useMemo(() => buildClaims(report), [report, lang]);
  const listenRef = useLatest(listen);

  useEffect(() => {
    void store.load();
    return () => void store.flush();
  }, [store]);

  return useMemo(
    () => ({ store, claims, byId: new Map(claims.map((c) => [c.id, c])), listen: (t: number) => listenRef.current(t) }),
    [store, claims, listenRef],
  );
}

function useLatest<T>(value: T): { current: T } {
  const [ref] = useState(() => ({ current: value }));
  ref.current = value;
  return ref;
}

export function useQa(): QaContextValue | null {
  return useContext(QaContext);
}

const NO_SNAPSHOT: AnnotationsSnapshot = { doc: { claims: {} }, state: "unavailable", error: null };
const noopSubscribe = () => () => {};

/** The current annotations document and save state (re-renders on every change). */
export function useQaSnapshot(): AnnotationsSnapshot {
  const qa = useQa();
  return useSyncExternalStore(qa ? qa.store.subscribe : noopSubscribe, qa ? qa.store.getSnapshot : () => NO_SNAPSHOT);
}
