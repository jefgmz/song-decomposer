// Mock of docs/api.md §4: a comparison computed from two fixture reports, and a recipe. The thresholds
// here only exist to show every status in the demo; the real ones live in the backend.
import type { CompareRow, CompareSide, Comparison, Job, Recipe, RowStatus, SongReport } from "../api/types";
import { bpm, db, keyName, lufs, num, pctValue } from "../lib/format";
import { FEEL_NAME, POCKET_ROLE_NAME, STEM_NAME } from "../lib/vocab";
import { L, buildArrangement } from "./demoSections";
import type { Spec } from "./demoSections";
import { say } from "./say";

const IDEA_BPM = 126;
const IDEA_SPECS: Spec[] = [
  { label: "intro", name: "Intro", bars: 16, from: L(0.5, 0, 0, 0.3), kick: true, confidence: 0.84 },
  { label: "build", name: "Build 1", bars: 24, from: L(0.6, 0.3, 0, 0.3), to: L(0.75, 0.5, 0.1, 0.5), kick: true, confidence: 0.45 },
  { label: "drop", name: "Drop 1", bars: 32, from: L(0.75, 0.6, 0.2, 0.5), kick: true, confidence: 0.82 },
  { label: "breakdown", name: "Breakdown", bars: 16, from: L(0.1, 0, 0.3, 0.6), kick: false, confidence: 0.88 },
  { label: "build", name: "Build 2", bars: 8, from: L(0.3, 0, 0.3, 0.6), to: L(0.7, 0.1, 0.3, 0.8), kick: true, confidence: 0.7 },
  { label: "drop", name: "Drop 2", bars: 32, from: L(0.78, 0.65, 0.25, 0.55), kick: true, confidence: 0.85 },
  { label: "outro", name: "Outro", bars: 16, from: L(0.6, 0.2, 0, 0.2), to: L(0.4, 0, 0, 0.1), kick: true, confidence: 0.8 },
];
const IDEA_BANDS_DB = [6.4, 4.0, 0.9, -2.1, -2.8, -2.2, -5.9];

/** A premaster in progress: quieter, bassier and shorter than the reference it derives from. */
export function workInProgressReport(ref: SongReport): SongReport {
  const r = structuredClone(ref);
  const arrangement = buildArrangement(IDEA_SPECS, IDEA_BPM, 0.2);
  r.source = { ...r.source, file: "Medianoche en la 18 v4 (premaster).wav", duration_s: arrangement.bars[arrangement.bars.length - 1].end_s + 2 };
  r.arrangement = arrangement;
  // Roles were measured over the other arrangement's bars.
  r.roles = null;
  r.alignment = null;
  if (r.tempo) {
    r.tempo.bpm = { ...r.tempo.bpm, value: IDEA_BPM };
    r.tempo.first_downbeat_s = { ...r.tempo.first_downbeat_s, value: 0.2 };
  }
  if (r.key) {
    r.key.key = { value: "A minor", confidence: 0.72, unit: null, note: null };
    r.key.camelot = "8A";
    r.key.alternatives = ["C major"];
  }
  if (r.loudness) r.loudness = { integrated_lufs: { ...r.loudness.integrated_lufs, value: -12.4 }, true_peak_dbtp: -1.2, lra_lu: 6.1, plr_db: 11.2, crest_db: 13.1 };
  if (r.groove?.swing_16) r.groove.swing_16 = { ...r.groove.swing_16, value: 50.4 };
  if (r.sound) {
    r.sound.spectral_balance.bands.forEach((b, i) => (b.db = IDEA_BANDS_DB[i]));
    r.sound.sidechain = { ...r.sound.sidechain, depth_db: 2.1 };
    r.sound.stereo = { ...r.sound.stereo, width: 0.29 };
  }
  return r;
}

/** What real analyses leave out: no swing, no clear pattern, no key, loudness or pocket. */
export function sparseReport(ref: SongReport): SongReport {
  const r = structuredClone(ref);
  r.source = { ...r.source, file: "Candela en 6-8 (boceto).wav" };
  if (r.groove) {
    r.groove.feel = { value: "ternary", confidence: 0.66, unit: null, note: null };
    r.groove.swing_16 = null;
    r.groove.swing_8 = null;
  }
  if (r.patterns) r.patterns = { ...r.patterns, best: null, matches: [] };
  r.key = null;
  r.loudness = null;
  r.pocket = null;
  r.voices = [];
  return r;
}

/** Another finished track of the same style, so there are enough references to pick from. */
export function referenceReport(ref: SongReport, file: string, v: { bpm: number; lufs: number; swing: number; width: number; tilt: number; bars: number[] }): SongReport {
  const r = structuredClone(ref);
  const [intro, build, drop1, down, drop2, outro] = v.bars;
  const arrangement = buildArrangement(
    [
      { label: "intro", name: "Intro", bars: intro, from: L(0.6, 0, 0, 0.2), kick: true, confidence: 0.85 },
      { label: "build", name: "Build", bars: build, from: L(0.7, 0.3, 0.1, 0.3), to: L(0.8, 0.5, 0.2, 0.6), kick: true, confidence: 0.6 },
      { label: "drop", name: "Drop 1", bars: drop1, from: L(0.9, 0.85, 0.4, 0.5), kick: true, confidence: 0.86 },
      { label: "breakdown", name: "Breakdown", bars: down, from: L(0.1, 0.05, 0.5, 0.7), kick: false, confidence: 0.9 },
      { label: "drop", name: "Drop 2", bars: drop2, from: L(0.92, 0.9, 0.4, 0.6), kick: true, confidence: 0.86 },
      { label: "outro", name: "Outro", bars: outro, from: L(0.6, 0.2, 0, 0.1), kick: true, confidence: 0.8 },
    ],
    v.bpm,
    0.1,
  );
  r.source = { ...r.source, file, duration_s: arrangement.bars[arrangement.bars.length - 1].end_s + 2 };
  r.arrangement = arrangement;
  r.roles = null;
  r.alignment = null;
  if (r.tempo) {
    r.tempo.bpm = { ...r.tempo.bpm, value: v.bpm };
    r.tempo.first_downbeat_s = { ...r.tempo.first_downbeat_s, value: 0.1 };
  }
  if (r.loudness) r.loudness = { ...r.loudness, integrated_lufs: { ...r.loudness.integrated_lufs, value: v.lufs }, crest_db: round1(1.8 - v.lufs) };
  if (r.groove?.swing_16) r.groove.swing_16 = { ...r.groove.swing_16, value: v.swing };
  if (r.sound) {
    r.sound.spectral_balance.bands.forEach((b, i) => (b.db = round1(b.db + v.tilt * (i - 3))));
    r.sound.stereo = { ...r.sound.stereo, width: v.width };
    r.sound.sidechain = { ...r.sound.sidechain, depth_db: round1(4.5 + v.tilt * 2) };
  }
  return r;
}

interface Analysed {
  job: Job;
  report: SongReport;
}

function side({ job, report }: Analysed): CompareSide {
  const arr = report.arrangement;
  return {
    id: job.id,
    filename: job.filename,
    duration_s: report.source.duration_s,
    bpm: report.tempo?.bpm.value ?? null,
    total_bars: arr?.bars.length ?? Math.floor((report.source.duration_s * (report.tempo?.bpm.value ?? 120)) / 240),
    sections: arr?.sections ?? [],
    energy_curve: arr?.energy_curve ?? [],
  };
}

const grade = (d: number, close: number, far: number): RowStatus => (Math.abs(d) < close ? "match" : Math.abs(d) < far ? "close" : "far");
const round1 = (x: number) => Math.round(x * 10) / 10;

/** A measure compared as a number, so a profile can use its median and range. */
interface NumberRow {
  a: number | null | undefined;
  b: number | null | undefined;
  show: (x: number) => string;
  close: number;
  far: number;
  advice: (d: number) => string;
}
type Draft = Omit<CompareRow, "a" | "b" | "status" | "advice" | "range"> & ({ num: NumberRow } | { row: Pick<CompareRow, "a" | "b" | "status" | "advice"> });

function drafts(a: SongReport, b: SongReport): Draft[] {
  const out: Draft[] = [];
  const firstDrop = (r: SongReport) => (r.arrangement ? (r.arrangement.sections.find((s) => s.label === "drop")?.start_bar ?? 0) : null);
  const decibels = (x: number) => `${num(x, 1)} dB`;
  out.push(
    {
      key: "loudness", group: "Dinámica", label: say("Integrated loudness", "Loudness integrada"), confidence: 1,
      num: {
        a: a.loudness?.integrated_lufs.value, b: b.loudness?.integrated_lufs.value, show: lufs, close: 1, far: 3,
        advice: (d) =>
          d < 0
            ? say(`You are ${num(-d, 1)} dB below: raise the level on the master with a limiter, after fixing the mix.`, `Estás ${num(-d, 1)} dB por debajo: sube el nivel en el master con un limiter, después de ajustar la mezcla.`)
            : say(`You are ${num(d, 1)} dB above: back off the limiter to get the punch back.`, `Estás ${num(d, 1)} dB por encima: baja el limiter para recuperar pegada.`),
      },
    },
    {
      key: "crest", group: "Dinámica", label: "Crest factor", confidence: 0.9,
      num: {
        a: a.loudness?.crest_db, b: b.loudness?.crest_db, show: decibels, close: 1.5, far: 4,
        advice: (d) =>
          d > 0
            ? say("Try gentle saturation or clipping on the drums before the limiter.", "Prueba saturación suave o clipping en la batería antes del limiter.")
            : say("Ease off the bus compression: your transients are more squashed.", "Afloja la compresión del bus: tus transitorios están más aplastados."),
      },
    },
  );
  // Band names of the fixtures (data, not text).
  const BAND_LABEL: Record<string, [string, string]> = { Sub: ["Sub level", "Nivel de sub"], Medios: ["Mids level", "Nivel de medios"], Brillo: ["Brightness level", "Nivel de brillo"] };
  for (const name of ["Sub", "Medios", "Brillo"]) {
    const level = (r: SongReport) => r.sound?.spectral_balance.bands.find((x) => x.name === name)?.db;
    out.push({
      key: `band.${name.toLowerCase()}`, group: "Mezcla", label: say(...BAND_LABEL[name]), confidence: 0.85,
      num: {
        a: level(a), b: level(b), show: db, close: 1, far: 2.5,
        advice: (d) =>
          d > 0
            ? say(`${num(d, 1)} dB too much: pull that area down with a shelf on the bus.`, `Te sobran ${num(d, 1)} dB: baja esa zona con un shelf en el bus.`)
            : say(`${num(-d, 1)} dB short: open that area with a gentle shelf.`, `Te faltan ${num(-d, 1)} dB: abre esa zona con un shelf suave.`),
      },
    });
  }
  out.push(
    {
      key: "width", group: "Mezcla", label: say("Stereo width", "Ancho estéreo"), confidence: 0.45,
      num: {
        a: a.sound?.stereo.width, b: b.sound?.stereo.width, show: (x) => num(x, 2), close: 0.08, far: 0.25,
        advice: () => say("Widen the hats and synths; keep the sub mono.", "Abre los hats y los synths en estéreo; deja el sub en mono."),
      },
    },
    {
      key: "sidechain", group: "Dinámica", label: say("Sidechain depth", "Profundidad del sidechain"), confidence: 0.68,
      num: {
        a: a.sound?.sidechain.depth_db, b: b.sound?.sidechain.depth_db, show: decibels, close: 1, far: 3,
        advice: (d) =>
          d < 0
            ? say("Increase the gain reduction of the kick-sidechained compressor on the bass.", "Aumenta la reducción del compresor con sidechain del kick sobre el bajo.")
            : say("Reduce the gain reduction of the kick-sidechained compressor on the bass.", "Baja la reducción del compresor con sidechain del kick sobre el bajo."),
      },
    },
  );
  if (a.tempo && b.tempo)
    out.push({ key: "tempo", group: "Groove", label: "Tempo", confidence: 0.76, row: { a: bpm(a.tempo.bpm.value), b: bpm(b.tempo.bpm.value), status: "info", advice: null } });
  out.push({
    key: "swing_16", group: "Groove", label: say("16th-note swing", "Swing de semicorcheas"), confidence: Math.min(a.groove?.swing_16?.confidence ?? 0, b.groove?.swing_16?.confidence ?? 0),
    num: { a: a.groove?.swing_16?.value, b: b.groove?.swing_16?.value, show: pctValue, close: 1, far: 3, advice: () => say("Apply the reference's groove template to your hats.", "Aplica la plantilla de groove de la referencia a tus hats.") },
  });
  if (a.groove && b.groove) {
    const [fa, fb] = [a.groove.feel.value, b.groove.feel.value];
    out.push({ key: "feel", group: "Groove", label: "Feel", confidence: 0.8, row: { a: FEEL_NAME[fa] ?? fa, b: FEEL_NAME[fb] ?? fb, status: fa === fb ? "match" : "far", advice: say("Change the grid of your drums.", "Cambia la rejilla de tu batería.") } });
  }
  if (a.pocket && b.pocket) {
    const [ra, rb] = [a.pocket.role.value, b.pocket.role.value];
    out.push({
      key: "pocket", group: "Groove", label: say("Bass vs. kick", "Bajo frente al kick"), confidence: 0.6,
      row: {
        a: POCKET_ROLE_NAME[ra] ?? ra, b: POCKET_ROLE_NAME[rb] ?? rb, status: ra === rb ? "match" : "close",
        advice: say("Move the bass notes so they answer the kick the way they do in the reference.", "Mueve las notas del bajo para que respondan al kick igual que en la referencia."),
      },
    });
  }
  if (a.key && b.key)
    out.push({
      key: "key", group: "Armonía", label: say("Key", "Tonalidad"), confidence: Math.min(a.key.key.confidence, b.key.key.confidence),
      row: { a: `${keyName(a.key.key.value)} (${a.key.camelot})`, b: `${keyName(b.key.key.value)} (${b.key.camelot})`, status: "info", advice: null },
    });
  out.push(
    {
      key: "first_drop", group: "Arreglo", label: say("First drop comes in", "Entrada del primer drop"), confidence: 0.8,
      num: {
        a: firstDrop(a), b: firstDrop(b), show: (x) => say(`bar ${num(x + 1, 0)}`, `compás ${num(x + 1, 0)}`), close: 1, far: 16,
        advice: (d) =>
          d > 0
            ? say(`Your drop lands ${num(d, 0)} bars later: shorten the build.`, `Tu drop llega ${num(d, 0)} compases más tarde: recorta el build.`)
            : say(`Your drop lands ${num(-d, 0)} bars earlier: give the build more room.`, `Tu drop llega ${num(-d, 0)} compases antes: dale más espacio al build.`),
      },
    },
    {
      key: "length", group: "Arreglo", label: say("Length", "Duración"), confidence: 0.95,
      num: {
        a: a.arrangement?.bars.length, b: b.arrangement?.bars.length, show: (x) => say(`${num(x, 0)} bars`, `${num(x, 0)} compases`), close: 8, far: 64,
        advice: () => say("Lengthen or shorten the last drop in 8-bar phrases.", "Alarga o recorta el último drop en frases de 8 compases."),
      },
    },
  );
  if (a.roles && b.roles) {
    const [pa, pb] = [a.roles.protagonist.value, b.roles.protagonist.value];
    out.push({
      key: "protagonist", group: "Roles", label: say("Lead element", "Protagonista"), confidence: 0.8,
      row: { a: STEM_NAME[pa], b: STEM_NAME[pb], status: pa === pb ? "match" : "close", advice: say("Give more level to the element that leads in the reference.", "Dale más nivel al elemento que manda en la referencia.") },
    });
  }
  return out;
}

function median(values: number[]): number {
  const v = [...values].sort((x, y) => x - y);
  const mid = v.length >> 1;
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
}
const position = (x: number, lo: number, hi: number) => (hi > lo ? (x - lo) / (hi - lo) : x === lo ? 0.5 : x > lo ? 1.5 : -0.5);

/** `A` against one reference, or against the median and range of several. */
export function buildComparison(A: Analysed, refs: Analysed[]): Comparison {
  const a = A.report;
  const profile = refs.length > 1;
  // "Closest to the median", by loudness alone.
  const level = (r: Analysed) => r.report.loudness?.integrated_lufs.value ?? -99;
  const mid = median(refs.map(level));
  const B = refs.reduce((best, r) => (Math.abs(level(r) - mid) < Math.abs(level(best) - mid) ? r : best));
  const b = B.report;
  const each = refs.map((r) => drafts(a, r.report));

  const rows = drafts(a, b).flatMap((d): CompareRow[] => {
    const { key, group, label, confidence } = d;
    if ("row" in d) return [{ key, group, label, confidence, range: null, ...d.row, advice: d.row.status === "match" ? null : d.row.advice }];
    const { a: x, show, close, far, advice } = d.num;
    const values = each.flatMap((list) => {
      const other = list.find((o) => o.key === key);
      return other && "num" in other && other.num.b != null ? [other.num.b] : [];
    });
    if (x == null || !values.length) return [];
    const y = median(values);
    const [lo, hi] = [Math.min(...values), Math.max(...values)];
    const inside = values.length >= 3 && x >= lo && x <= hi;
    const status = inside ? "match" : grade(x - y, close, far);
    return [
      {
        key, group, label, confidence, status, a: show(x), b: show(y),
        advice: status === "match" ? null : advice(x - y),
        range: values.length > 1 ? { lo: show(lo), hi: show(hi), a_pos: Math.round(position(x, lo, hi) * 1000) / 1000 } : null,
      },
    ];
  });

  const spectrum = (a.sound?.spectral_balance.bands ?? []).flatMap((band, i) => {
    const values = refs.flatMap((r) => r.report.sound?.spectral_balance.bands[i].db ?? []);
    if (!values.length) return [];
    const bdb = round1(median(values));
    const span = profile ? { b_lo_db: Math.min(...values), b_hi_db: Math.max(...values) } : {};
    return [{ name: band.name, lo_hz: band.lo_hz, hi_hz: band.hi_hz, a_db: band.db, b_db: bdb, diff_db: round1(band.db - bdb), ...span }];
  });

  const summary: string[] = [];
  const drop = rows.find((r) => r.key === "first_drop");
  if (a.arrangement && b.arrangement && drop) {
    const first = (r: SongReport) => (r.arrangement?.sections.find((s) => s.label === "drop")?.start_bar ?? 0) + 1;
    summary.push(
      say(`Your first drop comes in at **bar ${first(a)}**; the reference's, at **${first(b)}**.`, `Tu primer drop entra en el **compás ${first(a)}**; el de la referencia, en el **${first(b)}**.`),
      say(`The reference is ${b.arrangement.bars.length} bars long and your track ${a.arrangement.bars.length}.`, `La referencia dura ${b.arrangement.bars.length} compases y tu tema ${a.arrangement.bars.length}.`),
    );
  }

  const weight: Record<RowStatus, number> = { far: 0, close: 1, match: 9, info: 9 };
  const priorities = rows
    .filter((r) => weight[r.status] < 9 && r.advice && r.confidence >= 0.5)
    .sort((x, y) => weight[x.status] - weight[y.status])
    .slice(0, 5)
    .map((r) => ({ text: `**${r.label}:** ${r.advice}`, row: r.key }));

  const la = a.loudness?.integrated_lufs.value;
  const lb = b.loudness?.integrated_lufs.value;
  const target = la != null && lb != null ? Math.min(la, lb) : null;
  return {
    a: side(A),
    b: side(B),
    references: refs.map(({ job, report }) => ({ id: job.id, filename: job.filename, bpm: report.tempo?.bpm.value ?? null })),
    profile,
    gain_match_db: { a: target != null && la != null ? round1(target - la) : 0, b: target != null && lb != null ? round1(target - lb) : 0 },
    priorities,
    rows,
    spectrum,
    arrangement: { summary },
  };
}

export function buildRecipe(r: SongReport): Recipe {
  const step = (group: string, title: string, detail: string, confidence: number) => ({ group, title, detail, confidence });
  const [project, drums, bass, mix, arrangement] = [say("Project", "Proyecto"), say("Drums", "Batería"), say("Bass", "Bajo"), say("Mix", "Mezcla"), say("Arrangement", "Arreglo")];
  const tempo = r.tempo ? bpm(r.tempo.bpm.value) : say("the track's tempo", "el tempo del tema");
  const steps = [
    step(project, say(`Set the project to ${tempo}`, `Pon el proyecto a ${tempo}`), say("4/4 time. Import `drums.mid` at bar 1 as a guide.", "Compás de 4/4. Importa `drums.mid` en el compás 1 como guía."), 0.77),
  ];
  if (r.key)
    steps.push(
      step(project, say(`Work in ${keyName(r.key.key.value)}`, `Trabaja en ${keyName(r.key.key.value)}`), say("Turn on the scale in the piano roll for the bass and synths.", "Activa la escala en el piano roll para el bajo y los synths."), r.key.key.confidence),
    );
  steps.push(
    step(drums, say("Build the drum pattern", "Arma el patrón de batería"), say("Kick on all four quarter notes, clap on **2 and 4** and an open hat on the offbeat.", "Kick en las cuatro negras, clap en **2 y 4** y hat abierto en el contratiempo."), 0.86),
  );
  if (r.groove?.swing_16) {
    const swing = pctValue(r.groove.swing_16.value);
    steps.push(
      step(
        drums,
        say("Apply the groove", "Aplica el groove"),
        say(`${swing} swing on the hats: use \`groove_template.mid\` in Ableton or \u201cApply groove\u201d for FL Studio.`, `Swing de ${swing} en los hats: usa \`groove_template.mid\` en Ableton o «Aplicar groove» para FL Studio.`),
        0.7,
      ),
    );
  }
  const depth = num(r.sound?.sidechain.depth_db ?? 4, 0);
  const bars = r.arrangement?.bars.length ?? 0;
  steps.push(
    step(bass, say("Write the bass riff", "Escribe el riff de bajo"), say("A 2-bar riff; start from `bass.mid` and swap in your own sound.", "Riff de 2 compases; parte de `bass.mid` y cambia el sonido por el tuyo."), 0.68),
    step(bass, say("Keep the sub mono", "Deja el sub en mono"), say("Utility or Stereo Shaper below 120 Hz.", "Utility o Stereo Shaper por debajo de 120 Hz."), 0.93),
    step(mix, say("Sidechain the bass to the kick", "Sidechain del kick al bajo"), say(`Compressor with ~${depth} dB of reduction and ~165 ms release.`, `Compresor con ~${depth} dB de reducción y release de ~165 ms.`), 0.78),
    step(mix, say("Short reverb on the percussion", "Reverb corta en la percusión"), say("A send with a decay under 1 s.", "Un envío con decay menor a 1 s."), 0.42),
    step(arrangement, say(`Lay out the form in ${bars} bars`, `Monta la forma en ${bars} compases`), `${(r.arrangement?.sections ?? []).map((s) => `${s.name} (${s.end_bar - s.start_bar})`).join(", ")}.`, 0.8),
  );
  if (r.loudness) {
    const target = lufs(r.loudness.integrated_lufs.value);
    steps.push(step("Master", say(`Bring the master to ${target}`, `Lleva el master a ${target}`), say("Limiter at the end of the chain, ceiling at −1 dBTP.", "Limiter al final de la cadena, con el techo en −1 dBTP."), 0.9));
  }
  return { steps };
}
