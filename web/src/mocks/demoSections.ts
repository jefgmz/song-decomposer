// Hand-made, realistic Phase 2/3 sections for "Warehouse Lights (Club Mix)" (124 BPM, 184 bars), following
// docs/api.md §2 exactly. Built in code so the per-bar arrays stay consistent with the sections.
import type {
  Arrangement,
  BarInfo,
  Bassline,
  Roles,
  Section,
  SectionLabel,
  Sound,
  Stem,
  Transition,
} from "../api/types";
import { STEMS } from "../api/types";

function rng(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

const BPM = 124;
const FIRST_DOWNBEAT_S = 0.9699;
const N_BARS = 184;

type Layers = Record<Stem, number>;
export interface Spec {
  label: SectionLabel;
  name: string;
  bars: number;
  from: Layers;
  to?: Layers; // linear ramp across the section (builds)
  kick: boolean;
  confidence: number;
  vary?: number[]; // bars (relative to the section start) where something changes inside it
}

export const L = (drums: number, bass: number, vocals: number, other: number): Layers => ({
  drums,
  bass,
  vocals,
  other,
});

const SPECS: Spec[] = [
  { label: "intro", name: "Intro", bars: 16, from: L(0.62, 0.0, 0.0, 0.18), kick: true, confidence: 0.86 },
  { label: "build", name: "Build 1", bars: 16, from: L(0.7, 0.35, 0.05, 0.25), to: L(0.82, 0.6, 0.25, 0.45), kick: true, confidence: 0.64 },
  { label: "drop", name: "Drop 1", bars: 32, from: L(0.9, 0.85, 0.55, 0.6), kick: true, confidence: 0.83 },
  { label: "breakdown", name: "Breakdown", bars: 24, from: L(0.08, 0.05, 0.7, 0.72), kick: false, confidence: 0.91 },
  { label: "build", name: "Build 2", bars: 8, from: L(0.3, 0.1, 0.6, 0.6), to: L(0.85, 0.2, 0.75, 0.9), kick: true, confidence: 0.72 },
  { label: "drop", name: "Drop 2", bars: 48, from: L(0.95, 0.92, 0.6, 0.66), kick: true, confidence: 0.88, vary: [24] },
  { label: "breakdown", name: "Breakdown 2", bars: 8, from: L(0.15, 0.0, 0.5, 0.55), kick: false, confidence: 0.58 },
  { label: "drop", name: "Drop 3", bars: 16, from: L(0.93, 0.88, 0.3, 0.5), kick: true, confidence: 0.76 },
  { label: "outro", name: "Outro", bars: 16, from: L(0.72, 0.3, 0.0, 0.15), to: L(0.55, 0.0, 0.0, 0.05), kick: true, confidence: 0.81 },
];

const ACTIVE = 0.2;

/** Arrangement built from section specs. The transitions are Warehouse Lights's own, so other specs get none. */
export function buildArrangement(specs: Spec[] = SPECS, bpm = BPM, firstDownbeatS = FIRST_DOWNBEAT_S): Arrangement {
  const barS = (60 / bpm) * 4;
  const rand = rng(124);
  const bars: BarInfo[] = [];
  const sections: Section[] = [];
  let bar = 0;
  let prevActive: Set<Stem> = new Set();
  specs.forEach((spec, si) => {
    const sectionBars: BarInfo[] = [];
    for (let i = 0; i < spec.bars; i++) {
      const t = spec.bars > 1 ? i / (spec.bars - 1) : 0;
      const layers = {} as Layers;
      for (const s of STEMS) {
        const a = spec.from[s];
        const b = spec.to ? spec.to[s] : a;
        const base = a + (b - a) * t;
        // Phrase accents every 8 bars, a little bar-to-bar jitter.
        const accent = i % 8 === 7 ? -0.08 : 0;
        layers[s] = clamp(base + accent + (rand() - 0.5) * 0.08, 0, 1);
      }
      const energy = clamp(
        0.42 * layers.drums + 0.3 * layers.bass + 0.12 * layers.vocals + 0.16 * layers.other + 0.08,
        0,
        1,
      );
      const start = firstDownbeatS + bar * barS;
      const info: BarInfo = {
        index: bar,
        start_s: round(start, 3),
        end_s: round(start + barS, 3),
        energy: round(energy, 3),
        layers: {
          drums: round(layers.drums, 3),
          bass: round(layers.bass, 3),
          vocals: round(layers.vocals, 3),
          other: round(layers.other, 3),
        },
        kick: spec.kick && !(spec.label === "build" && si === 4 && i < 3),
      };
      bars.push(info);
      sectionBars.push(info);
      bar++;
    }
    const mean = (s: Stem) => sectionBars.reduce((acc, b) => acc + b.layers[s], 0) / sectionBars.length;
    const active = new Set(STEMS.filter((s) => mean(s) > ACTIVE));
    const first = sectionBars[0];
    const last = sectionBars[sectionBars.length - 1];
    sections.push({
      index: si,
      label: spec.label,
      name: spec.name,
      start_bar: first.index,
      end_bar: last.index + 1,
      start_s: first.start_s,
      end_s: last.end_s,
      energy: round(sectionBars.reduce((a, b) => a + b.energy, 0) / sectionBars.length, 3),
      confidence: spec.confidence,
      layers_in: si === 0 ? [...active] : STEMS.filter((s) => active.has(s) && !prevActive.has(s)),
      layers_out: si === 0 ? [] : STEMS.filter((s) => !active.has(s) && prevActive.has(s)),
      ...(spec.vary ? { variations: spec.vary.map((v) => first.index + v) } : {}),
    });
    prevActive = active;
  });

  const at = (b: number) => round(firstDownbeatS + b * barS, 3);
  const warehouseLightsTransitions: Transition[] = [
    { bar: 15, time_s: at(15) + 1.45, kind: "drum_fill", description: "Fill de snare en el último beat: entra el bajo", confidence: 0.71 },
    { bar: 31, time_s: at(31), kind: "riser", description: "Riser de ruido blanco de 1 compás antes del drop", confidence: 0.66 },
    { bar: 32, time_s: at(32), kind: "drop", description: "Drop: kick, bajo y vocal juntos", confidence: 0.87 },
    { bar: 64, time_s: at(64), kind: "kick_out", description: "Sale el kick y el bajo: empieza el breakdown", confidence: 0.92 },
    { bar: 84, time_s: at(84), kind: "filter_sweep", description: "Sweep de high-pass sobre los pads (4 compases)", confidence: 0.54 },
    { bar: 95, time_s: at(95) + 0.97, kind: "stop", description: "Silencio de medio compás antes del drop", confidence: 0.61 },
    { bar: 96, time_s: at(96), kind: "drop", description: "Drop 2 con el bajo completo", confidence: 0.9 },
    { bar: 144, time_s: at(144), kind: "kick_out", description: "Corte corto: queda la vocal con delay", confidence: 0.63 },
    { bar: 152, time_s: at(152), kind: "impact", description: "Impacto (crash + sub drop) al volver el groove", confidence: 0.48 },
    { bar: 168, time_s: at(168), kind: "filter_sweep", description: "Low-pass gradual sobre el bajo hacia el outro", confidence: 0.44 },
  ];

  return {
    bars,
    sections,
    transitions: specs === SPECS ? warehouseLightsTransitions : [],
    phrase_bars: 8,
    form: sections.map((s) => s.label).join(" · "),
    energy_curve: bars.map((b) => b.energy),
  };
}

function buildRoles(arr: Arrangement): Roles {
  const byBar = { drums: [], bass: [], vocals: [], other: [] } as Record<Stem, number[]>;
  const weight: Layers = L(1.15, 1.0, 0.85, 0.8);
  for (const b of arr.bars) {
    const raw = STEMS.map((s) => b.layers[s] * weight[s]);
    const sum = raw.reduce((a, x) => a + x, 0) || 1;
    STEMS.forEach((s, i) => byBar[s].push(round(raw[i] / sum, 3)));
  }
  const share = (s: Stem) => byBar[s].reduce((a, x) => a + x, 0) / byBar[s].length;
  const presence = (s: Stem) => arr.bars.filter((b) => b.layers[s] > ACTIVE).length / arr.bars.length;
  const character: Record<Stem, string> = {
    drums: "protagonista",
    bass: "acompañamiento",
    vocals: "acompañamiento",
    other: "textura",
  };
  return {
    protagonist: { value: "drums", confidence: 0.82, unit: null, note: null },
    stems: STEMS.map((s) => ({
      stem: s,
      share: round(share(s), 3),
      presence: round(presence(s), 3),
      character: character[s],
    })),
    by_section: arr.sections.map((sec) => {
      const idx = arr.bars.slice(sec.start_bar, sec.end_bar).map((b) => b.index);
      const ranking = STEMS.map((s) => ({
        stem: s,
        share: round(idx.reduce((a, i) => a + byBar[s][i], 0) / idx.length, 3),
      })).sort((a, b) => b.share - a.share);
      return { section_index: sec.index, lead: ranking[0].stem, ranking };
    }),
    by_bar: byBar,
    low_end: {
      sub_owner: { value: "kick", confidence: 0.69, unit: null, note: null },
      kick_bass_overlap_db: -7.5,
    },
    summary: [
      `La batería manda: se lleva el ${Math.round(share("drums") * 100)} % de la loudness percibida y suena en casi todo el tema.`,
      "Probablemente el sub (< 60 Hz) es del kick; el bajo vive arriba, entre 60 y 120 Hz.",
      "En los breakdowns la vocal y los pads pasan al frente: la batería cae por debajo del 10 %.",
      "El bajo entra en el compás 17 y sale solo en los breakdowns: es el motor de los drops.",
    ],
  };
}

function sidechainCurve(depthDb: number, releaseMs: number): number[] {
  const quarterMs = 60000 / BPM;
  return Array.from({ length: 32 }, (_, i) => {
    const t = (i / 31) * quarterMs;
    const attack = Math.min(1, t / 6);
    const rel = Math.exp(-Math.max(0, t - 6) / (releaseMs / 3));
    return round(-depthDb * attack * rel, 2);
  });
}

const sound: Sound = {
  spectral_balance: {
    bands: [
      { name: "Sub", lo_hz: 20, hi_hz: 60, db: 4.1 },
      { name: "Graves", lo_hz: 60, hi_hz: 250, db: 2.6 },
      { name: "Medios graves", lo_hz: 250, hi_hz: 500, db: -1.2 },
      { name: "Medios", lo_hz: 500, hi_hz: 2000, db: -2.4 },
      { name: "Medios agudos", lo_hz: 2000, hi_hz: 6000, db: -0.9 },
      { name: "Brillo", lo_hz: 6000, hi_hz: 12000, db: 0.4 },
      { name: "Aire", lo_hz: 12000, hi_hz: 20000, db: -2.6 },
    ],
    tilt_db_per_oct: -4.6,
    centroid_hz: 1840,
  },
  stereo: {
    width: 0.46,
    by_band: [
      { name: "Sub", lo_hz: 20, hi_hz: 60, width: 0.02 },
      { name: "Graves", lo_hz: 60, hi_hz: 250, width: 0.11 },
      { name: "Medios graves", lo_hz: 250, hi_hz: 500, width: 0.32 },
      { name: "Medios", lo_hz: 500, hi_hz: 2000, width: 0.48 },
      { name: "Medios agudos", lo_hz: 2000, hi_hz: 6000, width: 0.63 },
      { name: "Brillo", lo_hz: 6000, hi_hz: 12000, width: 0.71 },
      { name: "Aire", lo_hz: 12000, hi_hz: 20000, width: 0.77 },
    ],
    sub_mono: { value: true, confidence: 0.93, unit: null, note: null },
    correlation: 0.71,
  },
  sidechain: {
    detected: { value: true, confidence: 0.78, unit: null, note: null },
    depth_db: 5.8,
    release_ms: 165,
    target: "bass",
    curve: sidechainCurve(5.8, 165),
  },
  dynamics: {
    crest_db: 9.97,
    punch: 0.64,
    per_stem: { drums: { crest_db: 14.2 }, bass: { crest_db: 7.1 }, vocals: { crest_db: 11.8 }, other: { crest_db: 9.3 } },
  },
  attributes: [
    { key: "kick", label: "Kick", value: "corto y seco", confidence: 0.74 },
    { key: "sub", label: "Sub", value: "mono", confidence: 0.93 },
    { key: "tone", label: "Color", value: "cálido / oscuro", confidence: 0.81 },
    { key: "sidechain", label: "Sidechain", value: "bombeo marcado en el bajo", confidence: 0.78 },
    { key: "space", label: "Espacio", value: "reverb corta", confidence: 0.46 },
    { key: "master", label: "Master", value: "fuerte, poco rango", confidence: 0.9 },
  ],
  summary: [
    "Mezcla cálida: graves por encima de la media y medios recogidos, inclinación de −4,6 dB/oct.",
    "Sub en mono y agudos abiertos: imagen estéreo típica de club.",
    "Probablemente hay sidechain del kick al bajo (~6 dB, release de ~165 ms).",
  ],
};

const bassline: Bassline = {
  notes: 1418,
  range: ["F#1", "D#2"],
  root_histogram: { C: 0, "C#": 0.08, D: 0, "D#": 0.17, E: 0.05, F: 0.01, "F#": 0.11, G: 0.0, "G#": 0.46, A: 0.0, "A#": 0.02, B: 0.1 },
  movement: { value: "riff", confidence: 0.68, unit: null, note: null },
  key_support: null,
  summary: [
    "Probablemente un riff de 2 compases que gira sobre G# con saltos a D# y F#.",
    "El 46 % del tiempo el bajo está en G#: confirma la tónica de G# menor.",
    "Rango corto (F#1–D#2): todo el peso cae en 46–78 Hz.",
  ],
};

function clamp(x: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, x));
}
function round(x: number, d: number): number {
  const k = 10 ** d;
  return Math.round(x * k) / k;
}

export function demoSections(): { arrangement: Arrangement; roles: Roles; sound: Sound; bassline: Bassline } {
  const arrangement = buildArrangement();
  if (arrangement.bars.length !== N_BARS) throw new Error("mock arrangement out of sync");
  return { arrangement, roles: buildRoles(arrangement), sound, bassline };
}
