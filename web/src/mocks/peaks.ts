// Synthetic peaks.json (absolute peak 0..1 every 10 ms) that follows the bar layers, so the mock
// waveform shows kicks, breakdowns and drops where the arrangement says they are.
import type { Arrangement, Peaks, Stem } from "../api/types";
import { STEMS } from "../api/types";

const SR = 100;

export function synthPeaks(durationS: number, bpm: number, firstDownbeatS: number, arrangement?: Arrangement | null): Peaks {
  const n = Math.ceil(durationS * SR);
  const beat = 60 / bpm;
  const barLen = beat * 4;
  let seed = 7;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };

  const layersAt = (t: number): Record<Stem, number> & { kick: boolean } => {
    if (arrangement && arrangement.bars.length) {
      const k = Math.floor((t - arrangement.bars[0].start_s) / barLen);
      const b = arrangement.bars[Math.max(0, Math.min(arrangement.bars.length - 1, k))];
      if (t < arrangement.bars[0].start_s) return { drums: 0, bass: 0, vocals: 0, other: 0.1, kick: false };
      return { ...b.layers, kick: b.kick };
    }
    // Generic club shape when there is no arrangement: intro, drop, breakdown, drop, outro.
    const x = t / durationS;
    const bd = x > 0.45 && x < 0.55;
    return { drums: bd ? 0.1 : 0.85, bass: x < 0.1 || bd ? 0.05 : 0.8, vocals: 0.3, other: bd ? 0.8 : 0.45, kick: !bd };
  };

  const stems: Record<Stem | "mix", number[]> = { mix: [], drums: [], bass: [], vocals: [], other: [] };
  for (let i = 0; i < n; i++) {
    const t = i / SR;
    const l = layersAt(t);
    const rel = t - firstDownbeatS;
    const inBeat = ((rel % beat) + beat) % beat;
    const kickEnv = l.kick ? Math.exp(-inBeat / 0.06) : 0;
    const offbeat = Math.abs(inBeat - beat / 2) < 0.03 ? 1 : 0;
    const duck = l.kick ? 1 - 0.55 * Math.exp(-inBeat / 0.12) : 1;
    const phrase = 0.5 + 0.5 * Math.sin((rel / barLen) * Math.PI * 0.5);

    const drums = l.drums * Math.min(1, 0.95 * kickEnv + 0.45 * offbeat + 0.12 + 0.08 * rand());
    const bass = l.bass * duck * (0.65 + 0.15 * rand());
    const vocals = l.vocals * phrase * (0.35 + 0.35 * rand());
    const other = l.other * (0.4 + 0.15 * Math.sin(t * 0.9) + 0.1 * rand());
    const mix = Math.min(1, Math.sqrt(drums ** 2 + bass ** 2 + vocals ** 2 + other ** 2) * 1.05);

    stems.drums.push(r3(drums));
    stems.bass.push(r3(bass));
    stems.vocals.push(r3(vocals));
    stems.other.push(r3(other));
    stems.mix.push(r3(mix));
  }
  const out: Peaks["stems"] = { mix: stems.mix };
  for (const s of STEMS) out[s] = stems[s];
  return { sr_peaks: SR, duration_s: durationS, stems: out };
}

function r3(x: number): number {
  return Math.round(x * 1000) / 1000;
}
