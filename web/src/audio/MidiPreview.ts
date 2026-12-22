// Plays transcribed notes with a tiny synth on the StemPlayer's own AudioContext, in time with the stems.
//
// The stems are media elements and the synth is scheduled on the AudioContext clock, so the only thing that
// matters is the offset between both (`context time − media time`). It is constant while the audio flows:
// MediaClock measures it all the time, and any seek, stall or jump cancels what was scheduled and starts over.
import type { Note } from "../api/types";
import type { RollKind } from "../lib/notes";
import { drumOf, firstNoteFrom, longestNote } from "../lib/notes";
import type { StemPlayer } from "./StemPlayer";

const TICK_MS = 25;
/** While waiting for the audio to move after play or seek: do not miss the first hit. */
const LOCKING_TICK_MS = 5;
const LOOKAHEAD_S = 0.15;
/** Browsers slow timers down to about 1 Hz in hidden tabs. */
const HIDDEN_LOOKAHEAD_S = 1.3;
/** A hit this late still sounds; older ones are skipped. */
const LATE_S = 0.03;

/** Time for a cut bus to fade out before it is unplugged. */
const FADE_MS = 120;

const WINDOW = 21;
const STALL_S = 0.15;
const JUMP_S = 0.05;
/** Both clocks advance in steps of a few ms: smaller changes of the median are measurement noise. */
const DEADBAND_S = 0.003;

/** Offset between the AudioContext clock and a media element, from noisy readings of both. */
class MediaClock {
  private samples: number[] = [];
  private lastMedia = NaN;
  private movedAt = 0;
  private outliers = 0;
  private settled = false;
  /** Context time − media time, or null until the media is seen moving. */
  offset: number | null = null;

  reset(): void {
    this.samples = [];
    this.lastMedia = NaN;
    this.outliers = 0;
    this.settled = false;
    this.offset = null;
  }

  /** Feeds one reading. Returns false when the media stalled or jumped: whatever was scheduled is wrong. */
  observe(now: number, media: number): boolean {
    if (Number.isNaN(this.lastMedia)) {
      this.lastMedia = media;
      this.movedAt = now;
      return true;
    }
    if (media === this.lastMedia) {
      if (now - this.movedAt <= STALL_S) return true;
      this.reset();
      return false;
    }
    this.lastMedia = media;
    this.movedAt = now;
    const raw = now - media;
    if (this.offset !== null && Math.abs(raw - this.offset) > JUMP_S) {
      if (++this.outliers < 2) return true;
      this.reset();
      return false;
    }
    this.outliers = 0;
    this.samples.push(raw);
    const median = [...this.samples].sort((a, b) => a - b)[this.samples.length >> 1];
    // The first readings after a start are the noisiest: settle once the window fills up.
    const settled = this.samples.length === WINDOW;
    if (this.offset === null || Math.abs(median - this.offset) > DEADBAND_S || (settled && !this.settled)) this.offset = median;
    this.settled = settled;
    if (settled) this.samples.shift();
    return true;
  }
}

export class MidiPreview {
  private clock = new MediaClock();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private unsubscribe: () => void;
  private longest: number;
  private next: number | null = null;
  private ctx: AudioContext | null = null;
  private out: GainNode | null = null;
  /** Everything scheduled since the last start goes through one bus, so it can be cut at once. */
  private bus: GainNode | null = null;
  private live = new Set<AudioScheduledSourceNode>();
  private noise: AudioBuffer | null = null;

  constructor(
    private readonly player: StemPlayer,
    private readonly notes: Note[],
    private readonly kind: RollKind,
    private volume: number,
  ) {
    this.longest = longestNote(notes);
    // The player notifies on play, pause and seek: each one starts over from the new position.
    this.unsubscribe = player.subscribe(this.restart);
    this.restart();
  }

  setVolume(v: number): void {
    this.volume = v;
    if (this.out && this.ctx) this.out.gain.setTargetAtTime(v, this.ctx.currentTime, 0.015);
  }

  destroy(): void {
    this.unsubscribe();
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.cut();
    const { out } = this;
    if (out) setTimeout(() => out.disconnect(), FADE_MS);
  }

  private restart = (): void => {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.cut();
    this.clock.reset();
    if (this.player.getSnapshot().playing) this.tick();
  };

  private tick = (): void => {
    this.advance();
    this.timer = setTimeout(this.tick, this.clock.offset === null ? LOCKING_TICK_MS : TICK_MS);
  };

  private advance(): void {
    const ctx = this.player.context;
    if (!ctx) return;
    const media = this.player.currentTime;
    if (!this.player.running) this.clock.reset();
    else if (this.clock.observe(ctx.currentTime, media) && this.clock.offset !== null) {
      this.schedule(ctx, media, this.clock.offset);
      return;
    }
    if (this.clock.offset === null) this.cut();
  }

  private schedule(ctx: AudioContext, media: number, offset: number): void {
    const now = ctx.currentTime;
    const bus = this.bus ?? this.openBus(ctx);
    let i = this.next ?? firstNoteFrom(this.notes, media - this.longest - LATE_S);
    const until = now + (document.hidden ? HIDDEN_LOOKAHEAD_S : LOOKAHEAD_S) - offset;
    for (; i < this.notes.length && this.notes[i][0] < until; i++) {
      const [start, dur, pitch, velocity] = this.notes[i];
      const at = Math.max(now, start + offset);
      const level = Math.min(1, velocity / 127) ** 1.5;
      if (this.kind === "bass") {
        const end = start + offset + Math.max(0.06, dur);
        if (end - at > 0.03) this.playBass(ctx, bus, at, end, pitch, level);
      } else if (now - (start + offset) <= LATE_S) this.playDrum(ctx, bus, at, pitch, level);
    }
    this.next = i;
  }

  private openBus(ctx: AudioContext): GainNode {
    if (this.ctx !== ctx || !this.out) {
      this.ctx = ctx;
      this.noise = null;
      this.out = ctx.createGain();
      this.out.gain.value = this.volume;
      this.out.connect(ctx.destination);
    }
    const bus = ctx.createGain();
    bus.connect(this.out);
    this.bus = bus;
    return bus;
  }

  /** Silences and forgets everything scheduled, without a click. */
  private cut(): void {
    this.next = null;
    const { bus, ctx } = this;
    this.bus = null;
    if (!bus || !ctx) return;
    const now = ctx.currentTime;
    bus.gain.setTargetAtTime(0, now, 0.005);
    this.live.forEach((s) => s.stop(now + 0.04));
    this.live.clear();
    setTimeout(() => bus.disconnect(), FADE_MS);
  }

  private run(src: AudioScheduledSourceNode, at: number, end: number): void {
    this.live.add(src);
    src.addEventListener("ended", () => this.live.delete(src));
    src.start(at);
    src.stop(end);
  }

  // ---------------------------------------------------------------- voices

  /** One saw through a low-pass: enough harmonics to follow a sub line on laptop speakers. */
  private playBass(ctx: AudioContext, bus: GainNode, at: number, end: number, pitch: number, level: number): void {
    const osc = ctx.createOscillator();
    osc.type = "sawtooth";
    osc.frequency.value = 440 * 2 ** ((pitch - 69) / 12);
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = 700;
    const env = ctx.createGain();
    const peak = 0.4 * level;
    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(peak, at + 0.004);
    env.gain.setTargetAtTime(peak * 0.7, at + 0.004, 0.08);
    env.gain.setTargetAtTime(0, Math.max(at + 0.01, end - 0.02), 0.012);
    osc.connect(lp).connect(env).connect(bus);
    this.run(osc, at, end + 0.05);
  }

  private playDrum(ctx: AudioContext, bus: GainNode, at: number, pitch: number, level: number): void {
    switch (drumOf(pitch)) {
      case "kick":
        return this.playTone(ctx, bus, at, { from: 160, to: 48, sweep: 0.05, decay: 0.2, peak: 0.8 * level });
      case "perc":
        return this.playTone(ctx, bus, at, { from: 420, to: 300, sweep: 0.03, decay: 0.09, peak: 0.35 * level });
      case "snare":
        return this.playNoise(ctx, bus, at, { type: "bandpass", freq: 1900, decay: 0.12, peak: 0.6 * level });
      case "hihat":
        return this.playNoise(ctx, bus, at, { type: "highpass", freq: 7500, decay: 0.045, peak: 0.35 * level });
    }
  }

  private playTone(ctx: AudioContext, bus: GainNode, at: number, v: { from: number; to: number; sweep: number; decay: number; peak: number }): void {
    const osc = ctx.createOscillator();
    osc.frequency.setValueAtTime(v.from, at);
    osc.frequency.exponentialRampToValueAtTime(v.to, at + v.sweep);
    osc.connect(hitEnvelope(ctx, at, v)).connect(bus);
    this.run(osc, at, at + v.decay + 0.02);
  }

  private playNoise(ctx: AudioContext, bus: GainNode, at: number, v: { type: BiquadFilterType; freq: number; decay: number; peak: number }): void {
    const src = ctx.createBufferSource();
    src.buffer = this.noise ??= whiteNoise(ctx);
    const filter = ctx.createBiquadFilter();
    filter.type = v.type;
    filter.frequency.value = v.freq;
    src.connect(filter).connect(hitEnvelope(ctx, at, v)).connect(bus);
    this.run(src, at, at + v.decay + 0.02);
  }
}

/** Percussive envelope: instant attack, exponential decay. */
function hitEnvelope(ctx: AudioContext, at: number, v: { decay: number; peak: number }): GainNode {
  const env = ctx.createGain();
  env.gain.setValueAtTime(0, at);
  env.gain.linearRampToValueAtTime(Math.max(0.0002, v.peak), at + 0.001);
  env.gain.exponentialRampToValueAtTime(0.0001, at + v.decay);
  return env;
}

function whiteNoise(ctx: AudioContext): AudioBuffer {
  const buf = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * 0.25), ctx.sampleRate);
  const data = buf.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  return buf;
}
