// Multitrack player: one HTMLAudioElement per stem, each routed through a Web Audio GainNode, kept in
// sync with the first source ("master"). Elements stream (no full decode), so 6-minute stems start fast.

export interface Source {
  id: string; // "drums", "bass", ..., or "mix"
  url: string;
}

export type LoadState = "idle" | "loading" | "ready" | "error";

export interface PlayerSnapshot {
  load: LoadState;
  playing: boolean;
  /** Sources that failed to load (404, decode error). */
  failed: string[];
  /** True when there is at least one source to play. */
  playable: boolean;
}

const DRIFT_S = 0.03;
const SYNC_EVERY_MS = 500;

export class StemPlayer {
  private els = new Map<string, HTMLAudioElement>();
  private gains = new Map<string, GainNode>();
  private gainValues = new Map<string, number>();
  private ctx: AudioContext | null = null;
  private syncTimer: ReturnType<typeof setInterval> | null = null;
  private listeners = new Set<() => void>();
  private virtualTime = 0;
  private readyCount = 0;
  private snap: PlayerSnapshot;

  constructor(
    sources: Source[],
    readonly duration: number,
  ) {
    this.snap = { load: sources.length ? "loading" : "idle", playing: false, failed: [], playable: sources.length > 0 };
    for (const s of sources) {
      const el = new Audio();
      el.preload = "auto";
      el.src = s.url;
      el.addEventListener("canplay", this.onCanPlay, { once: true });
      el.addEventListener("error", () => this.onError(s.id));
      this.els.set(s.id, el);
      this.gainValues.set(s.id, 1);
    }
    this.master?.addEventListener("ended", () => this.pause());
  }

  // ---------------------------------------------------------------- state

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): PlayerSnapshot => this.snap;

  private set(patch: Partial<PlayerSnapshot>): void {
    this.snap = { ...this.snap, ...patch };
    this.listeners.forEach((l) => l());
  }

  private get master(): HTMLAudioElement | undefined {
    for (const [id, el] of this.els) if (!this.snap.failed.includes(id)) return el;
    return undefined;
  }

  get currentTime(): number {
    const m = this.master;
    return m && this.snap.playable ? m.currentTime : this.virtualTime;
  }

  /** The audio graph's context, once playback has started: another source on it shares the stems' clock. */
  get context(): AudioContext | null {
    return this.ctx;
  }

  /** True while the audio really advances: false when paused, seeking or waiting for data. */
  get running(): boolean {
    const m = this.master;
    return this.snap.playing && m !== undefined && !m.paused && !m.seeking && m.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA;
  }

  private onCanPlay = () => {
    this.readyCount++;
    if (this.readyCount >= this.els.size - this.snap.failed.length) this.set({ load: "ready" });
  };

  private onError(id: string): void {
    if (this.snap.failed.includes(id)) return;
    const failed = [...this.snap.failed, id];
    const all = failed.length >= this.els.size;
    this.set({
      failed,
      playable: !all,
      load: all ? "error" : this.readyCount >= this.els.size - failed.length ? "ready" : this.snap.load,
    });
    if (all) this.pause();
  }

  // ---------------------------------------------------------------- transport

  private ensureGraph(): void {
    if (this.ctx || typeof AudioContext === "undefined") return;
    try {
      this.ctx = new AudioContext();
      for (const [id, el] of this.els) {
        const src = this.ctx.createMediaElementSource(el);
        const g = this.ctx.createGain();
        g.gain.value = this.gainValues.get(id) ?? 1;
        src.connect(g).connect(this.ctx.destination);
        this.gains.set(id, g);
      }
    } catch {
      // Without Web Audio, fall back to element volume (no gain above 1).
      this.ctx = null;
    }
  }

  async play(): Promise<void> {
    if (!this.snap.playable || this.snap.playing) return;
    this.ensureGraph();
    await this.ctx?.resume();
    const t = this.currentTime;
    const live = this.liveEls();
    live.forEach((el) => (el.currentTime = t));
    try {
      await Promise.all(live.map((el) => el.play()));
    } catch {
      live.forEach((el) => el.pause());
      return;
    }
    this.set({ playing: true });
    this.syncTimer = setInterval(this.resync, SYNC_EVERY_MS);
  }

  pause(): void {
    this.liveEls().forEach((el) => el.pause());
    const m = this.master;
    if (m) this.virtualTime = m.currentTime;
    if (this.syncTimer) clearInterval(this.syncTimer);
    this.syncTimer = null;
    if (this.snap.playing) this.set({ playing: false });
  }

  toggle(): void {
    if (this.snap.playing) this.pause();
    else void this.play();
  }

  seek(t: number): void {
    const clamped = Math.max(0, Math.min(this.duration, t));
    this.virtualTime = clamped;
    this.liveEls().forEach((el) => (el.currentTime = clamped));
    this.listeners.forEach((l) => l());
  }

  /** Linear gain per source (0..1.5). Applied on the GainNode, or on element.volume without Web Audio. */
  setGain(id: string, value: number): void {
    this.gainValues.set(id, value);
    const g = this.gains.get(id);
    if (g && this.ctx) g.gain.setTargetAtTime(value, this.ctx.currentTime, 0.015);
    else {
      const el = this.els.get(id);
      if (el) el.volume = Math.min(1, value);
    }
  }

  private liveEls(): HTMLAudioElement[] {
    return [...this.els].filter(([id]) => !this.snap.failed.includes(id)).map(([, el]) => el);
  }

  private resync = () => {
    const m = this.master;
    if (!m) return;
    for (const el of this.liveEls()) {
      if (el !== m && Math.abs(el.currentTime - m.currentTime) > DRIFT_S) el.currentTime = m.currentTime;
    }
  };

  destroy(): void {
    this.pause();
    for (const el of this.els.values()) {
      el.removeAttribute("src");
      el.load();
    }
    this.els.clear();
    void this.ctx?.close();
    this.ctx = null;
    this.listeners.clear();
  }
}
