// Synthetic transcription for the mock (docs/api.md §5): a tech-house kit and a 2-bar bass riff that follow
// the bar layers, with some swing, humanized timing and fills, so the piano roll looks like a real one.
import type { BarInfo, Note, Notes, SongReport } from "../api/types";

const KICK = 36;
const SNARE = 38;
const HAT = 42;
const PERC = 63;
const G1 = 32; // G#1, the root of Warehouse Lights

/** Two bars in sixteenths: [step, length in steps, semitones from the root, accent]. */
const RIFF: [number, number, number, number][] = [
  [2, 1.5, 0, 0.9], [6, 1, 0, 0.7], [7, 1, 7, 0.55], [10, 1.5, 0, 0.95], [14, 1.8, -2, 0.75],
  [18, 1.5, 0, 0.9], [22, 1, 0, 0.7], [23, 1, 3, 0.6], [26, 1, 0, 0.9], [28, 1, 7, 0.65], [30, 1.8, 5, 0.8],
];
const PERC_STEPS = [3, 6, 11, 14];

function rng(seed: number): () => number {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

/** Bars of an "old" analysis without arrangement: a plain groove with a break in the middle. */
function plainBars(r: SongReport): BarInfo[] {
  const len = 240 / (r.tempo?.bpm.value ?? 124);
  const t0 = r.tempo?.first_downbeat_s.value ?? 0;
  const n = Math.floor((r.source.duration_s - t0) / len);
  return Array.from({ length: n }, (_, i) => {
    const rest = i > n * 0.45 && i < n * 0.55;
    return { index: i, start_s: t0 + i * len, end_s: t0 + (i + 1) * len, energy: 0.7, kick: !rest, layers: { drums: rest ? 0.1 : 0.85, bass: 0, vocals: 0, other: 0.4 } };
  });
}

export function synthNotes(r: SongReport): Notes {
  const rand = rng(909);
  const swing = ((r.groove?.swing_16?.value ?? 50) - 50) / 100;
  const drums: Note[] = [];
  const bass: Note[] = [];
  const ms3 = (x: number) => Math.round(x * 1000) / 1000;

  for (const bar of r.arrangement?.bars ?? plainBars(r)) {
    const step = (bar.end_s - bar.start_s) / 16;
    const at = (s: number) => bar.start_s + (s + (s % 2 === 1 ? swing * 2 : 0)) * step;
    const hit = (s: number, pitch: number, level: number, late = 0) => {
      const velocity = Math.round(Math.max(1, Math.min(127, (level + (rand() - 0.5) * 0.12) * 127)));
      drums.push([ms3(Math.max(0, at(s) + (late + (rand() - 0.5) * 3) / 1000)), 0.05, pitch, velocity]);
    };
    const { drums: d, bass: b } = bar.layers;
    const fill = bar.index % 16 === 15;
    if (bar.kick) for (const s of fill ? [0, 4, 8] : [0, 4, 8, 12]) hit(s, KICK, 0.92);
    if (d > 0.5) {
      hit(4, SNARE, 0.8, 4);
      hit(12, SNARE, 0.84, 4);
      for (let s = 0; s < 16; s++) if (s % 4 === 2 || d > 0.72) hit(s, HAT, s % 4 === 2 ? 0.78 : 0.34, 2);
      for (const s of PERC_STEPS) if (rand() < 0.85) hit(s, PERC, 0.5, 6);
    }
    if (fill && d > 0.3) for (const s of [13, 14, 15]) hit(s, SNARE, 0.4 + (s - 12) * 0.12);
    if (b > 0.2)
      for (const [s, len, semis, accent] of RIFF) {
        if (Math.floor(s / 16) !== bar.index % 2) continue;
        const level = (0.6 + 0.4 * b) * accent + (rand() - 0.5) * 0.06;
        bass.push([ms3(at(s % 16) + 0.004), ms3(len * step * 0.92), G1 + semis, Math.round(Math.max(1, Math.min(127, level * 127)))]);
      }
  }
  drums.sort((x, y) => x[0] - y[0]);
  return { drums, bass };
}
