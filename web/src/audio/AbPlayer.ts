// A/B player for a track and its reference. While playing, both files run at the same time and only the
// active one is audible, so the switch is instant and lands on the equivalent moment after a shared jump.
// Each side keeps its own position. Loudness matching is a fixed gain per side.
import type { LoadState } from "./StemPlayer";

export type Side = "a" | "b";
const SIDES: readonly Side[] = ["a", "b"];

export interface AbSide {
  url: string | null;
  duration: number;
  /** Loudness-matching gain in dB (≤ 0). */
  gainDb: number;
}

export interface AbSnapshot {
  load: LoadState;
  playing: boolean;
  active: Side;
  failed: Side[];
  /** True when at least one side has audio. */
  playable: boolean;
}

/** Short enough to feel instant, long enough not to click. */
const SWITCH_TAU_S = 0.004;

export class AbPlayer {
  private els: Partial<Record<Side, HTMLAudioElement>> = {};
  private gains: Partial<Record<Side, GainNode>> = {};
  private ready = new Set<Side>();
  private virtual: Record<Side, number> = { a: 0, b: 0 };
  private ctx: AudioContext | null = null;
  private starting = false;
  private destroyed = false;
  private listeners = new Set<() => void>();
  private snap: AbSnapshot;

  constructor(private readonly sides: Record<Side, AbSide>) {
    const failed: Side[] = [];
    for (const s of SIDES) {
      const url = sides[s].url;
      if (!url) {
        failed.push(s);
        continue;
      }
      const el = new Audio();
      el.preload = "auto";
      el.src = url;
      el.addEventListener("canplay", () => this.settle(s, true), { once: true });
      el.addEventListener("error", () => this.settle(s, false));
      el.addEventListener("ended", () => this.snap.active === s && this.pause());
      this.els[s] = el;
    }
    const playable = failed.length < SIDES.length;
    this.snap = { load: playable ? "loading" : "idle", playing: false, active: "a", failed, playable };
    this.applyGains();
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): AbSnapshot => this.snap;

  private set(patch: Partial<AbSnapshot>): void {
    this.snap = { ...this.snap, ...patch };
    this.listeners.forEach((l) => l());
  }

  private settle(s: Side, ok: boolean): void {
    if (this.destroyed) return;
    if (ok) this.ready.add(s);
    const failed = ok || this.snap.failed.includes(s) ? this.snap.failed : [...this.snap.failed, s];
    const playable = failed.length < SIDES.length;
    const waiting = SIDES.some((x) => !failed.includes(x) && !this.ready.has(x));
    if (failed.includes(this.snap.active)) this.pause();
    this.set({ failed, playable, load: !playable ? "error" : waiting ? "loading" : "ready" });
  }

  private live(s: Side): HTMLAudioElement | undefined {
    return this.snap.failed.includes(s) ? undefined : this.els[s];
  }

  time(s: Side): number {
    return this.live(s)?.currentTime ?? this.virtual[s];
  }
  get currentTime(): number {
    return this.time(this.snap.active);
  }

  /** Linear output level of a side right now. */
  private level(s: Side): number {
    return s === this.snap.active ? Math.min(1, 10 ** (this.sides[s].gainDb / 20)) : 0;
  }

  private applyGains(): void {
    for (const s of SIDES) {
      const g = this.gains[s];
      const el = this.els[s];
      if (g && this.ctx) g.gain.setTargetAtTime(this.level(s), this.ctx.currentTime, SWITCH_TAU_S);
      else if (el) el.volume = this.level(s);
    }
  }

  private ensureGraph(): void {
    if (this.ctx || typeof AudioContext === "undefined") return;
    const ctx = new AudioContext();
    this.ctx = ctx;
    for (const s of SIDES) {
      const el = this.els[s];
      if (!el) continue;
      const g = ctx.createGain();
      g.gain.value = this.level(s);
      ctx.createMediaElementSource(el).connect(g).connect(ctx.destination);
      el.volume = 1;
      this.gains[s] = g;
    }
  }

  async play(): Promise<void> {
    if (!this.live(this.snap.active) || this.snap.playing || this.starting) return;
    this.starting = true;
    try {
      this.ensureGraph();
      await this.ctx?.resume();
      if (this.destroyed) return;
      const { active } = this.snap;
      // The silent side is best effort, and stays where it is if it already reached its end.
      const other = this.live(active === "a" ? "b" : "a");
      if (other && !other.ended) other.play().catch(() => undefined);
      await this.live(active)?.play();
      if (!this.destroyed) this.set({ playing: true });
    } catch {
      this.stopElements();
    } finally {
      this.starting = false;
    }
  }

  private stopElements(): void {
    for (const s of SIDES) this.els[s]?.pause();
  }

  pause(): void {
    this.stopElements();
    if (this.snap.playing) this.set({ playing: false });
  }

  toggle(): void {
    if (this.snap.playing) this.pause();
    else void this.play();
  }

  switchTo(s: Side): void {
    if (s === this.snap.active) return;
    this.set({ active: s });
    this.applyGains();
    if (!this.snap.playing) return;
    const el = this.live(s);
    if (!el || el.ended) this.pause();
    else if (el.paused) el.play().catch(() => this.pause());
  }

  switch(): void {
    this.switchTo(this.snap.active === "a" ? "b" : "a");
  }

  /** Moves one or both sides. While playing, a side that had ended starts again from its new position. */
  seek(to: Partial<Record<Side, number>>): void {
    for (const s of SIDES) {
      const t = to[s];
      if (t === undefined) continue;
      const clamped = Math.max(0, Math.min(this.sides[s].duration, t));
      this.virtual[s] = clamped;
      const el = this.live(s);
      if (!el) continue;
      el.currentTime = clamped;
      if (this.snap.playing && el.paused) el.play().catch(() => undefined);
    }
    this.listeners.forEach((l) => l());
  }

  destroy(): void {
    this.destroyed = true;
    this.listeners.clear();
    for (const s of SIDES) {
      const el = this.els[s];
      if (!el) continue;
      el.pause();
      el.removeAttribute("src");
      el.load();
    }
    this.els = {};
    void this.ctx?.close();
    this.ctx = null;
  }
}
