// Per-track annotations store: optimistic edits, one debounced PUT of the whole document (~500 ms).
import { ApiError, api } from "../api";
import type { Annotations, ClaimReview } from "../api/types";

export type SaveState =
  | "loading" // first GET in flight
  | "unavailable" // the backend has no annotations endpoint (or it failed): reviews are hidden
  | "idle" // loaded, nothing changed yet
  | "pending" // changed, waiting for the debounce
  | "saving"
  | "saved"
  | "error";

export interface AnnotationsSnapshot {
  doc: Annotations;
  state: SaveState;
  error: unknown;
}

const DEBOUNCE_MS = 500;
const EMPTY: Annotations = { claims: {}, genre: null, free_notes: null };

export class AnnotationsStore {
  private snap: AnnotationsSnapshot = { doc: EMPTY, state: "loading", error: null };
  private listeners = new Set<() => void>();
  private timer: ReturnType<typeof setTimeout> | undefined;
  private dirty = false;
  private saving = false;
  private loaded = false;

  constructor(
    readonly jobId: string,
    /** The track was re-analyzed meanwhile (409): this document belongs to a report that is gone. */
    private readonly onConflict: () => void,
  ) {}

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): AnnotationsSnapshot => this.snap;

  private set(patch: Partial<AnnotationsSnapshot>): void {
    this.snap = { ...this.snap, ...patch };
    this.listeners.forEach((l) => l());
  }

  async load(): Promise<void> {
    if (this.loaded) return;
    this.loaded = true;
    if (this.snap.state === "unavailable") this.set({ state: "loading", error: null });
    try {
      const doc = await api.getAnnotations(this.jobId);
      // Edits made while loading win over the server copy.
      if (this.dirty) return;
      const clean: Annotations = { ...doc, claims: doc?.claims ?? {} };
      this.set({ doc: clean, state: "idle", error: null });
    } catch (e) {
      this.loaded = false;
      this.set({ state: "unavailable", error: e });
    }
  }

  review(claim: string): ClaimReview | undefined {
    return this.snap.doc.claims[claim];
  }

  setReview(claim: string, review: ClaimReview | null): void {
    const claims = { ...this.snap.doc.claims };
    if (review) claims[claim] = review;
    else delete claims[claim];
    this.change({ ...this.snap.doc, claims });
  }

  setMeta(patch: Pick<Annotations, "genre" | "free_notes">): void {
    this.change({ ...this.snap.doc, ...patch });
  }

  private change(doc: Annotations): void {
    this.dirty = true;
    this.set({ doc, state: this.saving ? "saving" : "pending" });
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.flush(), DEBOUNCE_MS);
  }

  /** Sends the latest document now (also used for "Reintentar" and when leaving the page). */
  async flush(): Promise<void> {
    clearTimeout(this.timer);
    if (this.saving || !this.dirty) return;
    this.saving = true;
    this.dirty = false;
    this.set({ state: "saving" });
    const { claims, genre, free_notes, analyzers } = this.snap.doc;
    try {
      await api.putAnnotations(this.jobId, { claims, genre: genre ?? null, free_notes: free_notes ?? null, analyzers });
      this.saving = false;
      if (this.dirty) {
        this.set({ state: "pending" });
        this.timer = setTimeout(() => void this.flush(), DEBOUNCE_MS);
      } else {
        this.set({ state: "saved", error: null });
      }
    } catch (e) {
      this.saving = false;
      if (e instanceof ApiError && e.status === 409) {
        // Retrying would fail forever: drop the edits and let the page reload report and annotations.
        this.dirty = false;
        clearTimeout(this.timer);
        this.onConflict();
        return;
      }
      this.dirty = true;
      this.set({ state: "error", error: e });
    }
  }
}
