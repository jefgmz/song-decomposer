// Demo audio for the mock: the synthetic notes rendered as four small WAV stems (8 kHz, 8 bits), so the player, the
// mixer and the MIDI preview can be tried and measured without a backend.
import type { Note, SongReport, Stem } from "../api/types";
import { STEMS } from "../api/types";
import { drumOf } from "../lib/notes";
import { synthNotes } from "./notes";

const SR = 8000;

function render(n: number, notes: Note[], voice: (note: Note, i: number) => number, lengthOf: (note: Note) => number): Float32Array {
  const out = new Float32Array(n);
  for (const note of notes) {
    const from = Math.round(note[0] * SR);
    const len = Math.round(lengthOf(note) * SR);
    for (let i = 0; i < len && from + i < n; i++) out[from + i] += (note[3] / 127) * voice(note, i);
  }
  return out;
}

const sine = (hz: number, i: number) => Math.sin((2 * Math.PI * hz * i) / SR);
const noise = () => Math.random() * 2 - 1;

function drumVoice(note: Note, i: number): number {
  const t = i / SR;
  switch (drumOf(note[2])) {
    case "kick":
      return 0.8 * Math.exp(-t / 0.07) * Math.sin(2 * Math.PI * (50 * t + 3 * (1 - Math.exp(-t / 0.03))));
    case "snare":
      return 0.35 * Math.exp(-t / 0.04) * noise();
    case "hihat":
      return 0.18 * Math.exp(-t / 0.015) * noise();
    default:
      return 0.25 * Math.exp(-t / 0.03) * sine(330, i);
  }
}

function bassVoice(note: Note, i: number): number {
  const hz = 440 * 2 ** ((note[2] - 69) / 12);
  const env = Math.min(1, i / 40, Math.max(0, (note[1] * SR - i) / 80));
  return 0.3 * env * (sine(hz, i) + 0.5 * sine(2 * hz, i) + 0.25 * sine(3 * hz, i));
}

/** Vocals and synths: a soft chord whose level follows the bar layers. */
function pad(n: number, report: SongReport, stem: Stem, chord: number[]): Float32Array {
  const out = new Float32Array(n);
  for (const bar of report.arrangement?.bars ?? []) {
    const end = Math.min(n, Math.round(bar.end_s * SR));
    const level = (0.12 * bar.layers[stem]) / chord.length;
    for (let i = Math.max(0, Math.round(bar.start_s * SR)); i < end; i++) for (const hz of chord) out[i] += level * sine(hz, i);
  }
  return out;
}

function wavUrl(samples: Float32Array): string {
  const buf = new ArrayBuffer(44 + samples.length);
  const v = new DataView(buf);
  const ascii = (at: number, s: string) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  ascii(0, "RIFF");
  v.setUint32(4, 36 + samples.length, true);
  ascii(8, "WAVEfmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, SR, true);
  v.setUint32(28, SR, true);
  v.setUint16(32, 1, true);
  v.setUint16(34, 8, true);
  ascii(36, "data");
  v.setUint32(40, samples.length, true);
  const bytes = new Uint8Array(buf, 44);
  for (let i = 0; i < samples.length; i++) bytes[i] = 128 + Math.round(127 * Math.max(-1, Math.min(1, samples[i])));
  return URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
}

/** Blob URLs of the four stems. */
export function synthStems(report: SongReport): Record<Stem, string> {
  const n = Math.ceil(report.source.duration_s * SR);
  const { drums, bass } = synthNotes(report);
  const samples: Record<Stem, () => Float32Array> = {
    drums: () => render(n, drums, drumVoice, () => 0.25),
    bass: () => render(n, bass, bassVoice, (note) => note[1]),
    vocals: () => pad(n, report, "vocals", [622.25]),
    other: () => pad(n, report, "other", [207.65, 246.94, 311.13]),
  };
  return Object.fromEntries(STEMS.map((s) => [s, wavUrl(samples[s]())])) as Record<Stem, string>;
}
