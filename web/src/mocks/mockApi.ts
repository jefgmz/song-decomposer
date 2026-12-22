// In-memory backend for `npm run dev:mock`: fixtures from real reports plus hand-made Phase 2/3
// sections, a job list with every status, and simulated progress for running jobs.
import { getLang } from "../i18n";
import { say } from "./say";
import type { Api } from "../api/client";
import { ApiError } from "../api/client";
import type { Annotations, Health, Job, JobSummary, Notes, Peaks, QaSummary, ReliabilityRow, SongReport, Stem, Verdict } from "../api/types";
import { buildComparison, buildRecipe, referenceReport, sparseReport, workInProgressReport } from "./compare";
import { shapeOf } from "../lib/shape";
import { CLAIM_GROUP_LABEL, claimGroup } from "../lib/claims";
import warehouseLightsJson from "./fixtures/warehouse-lights.report.json";
import paperMoonJson from "./fixtures/paper-moon.report.json";
import { demoSections } from "./demoSections";
import { synthNotes } from "./notes";
import { synthPeaks } from "./peaks";
import { synthStems } from "./stems";

const warehouseLights: SongReport = { ...(warehouseLightsJson as unknown as SongReport), ...demoSections() };
warehouseLights.artifacts = { ...warehouseLights.artifacts, bass_midi: "bass.mid" };
// The key was corrected by the bassline (backend note shown under the key).
warehouseLights.key = warehouseLights.key && {
  ...warehouseLights.key,
  key: { ...warehouseLights.key.key, note: "según el bajo; el detector armónico decía B major" },
};
warehouseLights.alignment = { bar_one_audio_s: -0.27 };
// The report counts the notes the piano roll shows.
if (warehouseLights.bassline) warehouseLights.bassline.notes = synthNotes(warehouseLights).bass.length;
// Paper Moon stays an "old" analysis: no arrangement / roles / sound / bassline.
const paperMoon = paperMoonJson as unknown as SongReport;

// "Your track" for the comparison: a less finished mix than Warehouse Lights.
const idea = workInProgressReport(warehouseLights);
// A report full of nulls, as real ones can be.
const sparse = sparseReport(warehouseLights);

/** English for the Spanish texts the mock jobs carry: they are answered in the UI's language (`jobOut`). */
const JOB_TEXT_EN: Record<string, string> = {
  "En cola": "Queued",
  "Decodificando audio": "Decoding audio",
  "Midiendo loudness": "Measuring loudness",
  "Separando stems (Demucs)": "Separating stems (Demucs)",
  "Detectando batería": "Detecting drums",
  "Construyendo el grid": "Building the grid",
  "Midiendo groove y swing": "Measuring groove and swing",
  "Analizando el arreglo": "Analyzing the arrangement",
  "Roles y estética de sonido": "Roles and sound character",
  "Exportando MIDI y stems": "Exporting MIDI and stems",
  "No se pudo decodificar el audio: el archivo parece truncado (ffmpeg terminó con código 1).":
    "Could not decode the audio: the file looks truncated (ffmpeg exited with code 1).",
  "No se pudo re-analizar; se conserva el análisis anterior. Faltó memoria al separar los stems.":
    "Could not analyze it again; the previous analysis is kept. Ran out of memory while separating the stems.",
};
const inLang = (text: string | null): string | null => (text && getLang() === "en" ? (JOB_TEXT_EN[text] ?? text) : text);
const jobOut = <T extends Job>(job: T): T => ({ ...clone(job), stage: inLang(job.stage), error: inLang(job.error) });

const STAGES: [number, string][] = [
  [0.0, "En cola"],
  [0.02, "Decodificando audio"],
  [0.06, "Midiendo loudness"],
  [0.1, "Separando stems (Demucs)"],
  [0.55, "Detectando batería"],
  [0.68, "Construyendo el grid"],
  [0.76, "Midiendo groove y swing"],
  [0.84, "Analizando el arreglo"],
  [0.9, "Roles y estética de sonido"],
  [0.96, "Exportando MIDI y stems"],
];

interface MockJob {
  job: Job;
  report: SongReport | null;
  runStart: number | null; // ms timestamp when it started running
  runMs: number;
  failWith: string | null;
}

const now = Date.now();
const iso = (msAgo: number) => new Date(now - msAgo).toISOString();
const H = 3600_000;

function summaryFields(r: SongReport | null): Pick<JobSummary, "bpm" | "key" | "camelot" | "pattern" | "lufs" | "shape"> {
  return {
    bpm: r?.tempo?.bpm.value ?? null,
    key: r?.key?.key.value ?? null,
    camelot: r?.key?.camelot ?? null,
    pattern: r?.patterns ? (r.patterns.matches[0]?.label ?? r.patterns.best?.value ?? null) : null,
    lufs: r?.loudness?.integrated_lufs.value ?? null,
    shape: r ? shapeOf(r) : null,
  };
}

function finishedJob(id: string, report: SongReport, daysAgo: number): MockJob {
  const at = daysAgo * 24 * H;
  return {
    job: { id, filename: report.source.file, status: "done", stage: null, progress: 1, created_at: iso(at), finished_at: iso(at - 200_000), error: null, duration_s: report.source.duration_s },
    report,
    runStart: null,
    runMs: 0,
    failWith: null,
  };
}

const jobs: MockJob[] = [
  {
    job: {
      id: "3f9a1c2b7d40",
      filename: "1A - Low Tide (Original Mix).wav",
      status: "running",
      stage: "Separando stems (Demucs)",
      progress: 0.3,
      created_at: iso(60_000),
      finished_at: null,
      error: null,
      duration_s: 371.2,
    },
    report: { ...warehouseLights, source: { ...warehouseLights.source, file: "1A - Low Tide (Original Mix).wav" } },
    runStart: Date.now() - 0.3 * 40_000,
    runMs: 40_000,
    failWith: null,
  },
  {
    job: {
      id: "a1b2c3d4e5f6",
      filename: "1A - Warehouse Lights (Club Mix).mp3",
      status: "done",
      stage: null,
      progress: 1,
      created_at: iso(2 * H),
      finished_at: iso(2 * H - 210_000),
      error: null,
      duration_s: warehouseLights.source.duration_s,
    },
    report: warehouseLights,
    runStart: null,
    runMs: 0,
    failWith: null,
  },
  {
    job: {
      id: "b7d1e0a94c33",
      filename: idea.source.file,
      status: "done",
      stage: null,
      progress: 1,
      created_at: iso(5 * H),
      finished_at: iso(5 * H - 180_000),
      error: null,
      duration_s: idea.source.duration_s,
    },
    report: idea,
    runStart: null,
    runMs: 0,
    failWith: null,
  },
  {
    job: {
      id: "0ddba11c0de5",
      filename: sparse.source.file,
      status: "done",
      stage: null,
      progress: 1,
      created_at: iso(8 * H),
      finished_at: iso(8 * H - 180_000),
      error: null,
      duration_s: sparse.source.duration_s,
    },
    report: sparse,
    runStart: null,
    runMs: 0,
    failWith: null,
  },
  {
    job: {
      id: "77e0d9c8b1a2",
      filename: "1A - Second Wind (Original Mix).aiff",
      status: "error",
      stage: "Decodificando audio",
      progress: 0.02,
      created_at: iso(26 * H),
      finished_at: iso(26 * H - 4000),
      error: "No se pudo decodificar el audio: el archivo parece truncado (ffmpeg terminó con código 1).",
      duration_s: null,
    },
    report: { ...paperMoon, source: { ...paperMoon.source, file: "1A - Second Wind (Original Mix).aiff" } },
    runStart: null,
    runMs: 25_000,
    failWith: null,
  },
  {
    job: {
      id: "c0ffee123456",
      filename: "1A - Paper Moon (Original Mix).mp3",
      status: "done",
      stage: null,
      progress: 1,
      created_at: iso(3 * 24 * H),
      finished_at: iso(3 * 24 * H - 190_000),
      error: "No se pudo re-analizar; se conserva el análisis anterior. Faltó memoria al separar los stems.",
      duration_s: paperMoon.source.duration_s,
    },
    report: paperMoon,
    runStart: null,
    runMs: 0,
    failWith: null,
  },
  // References for a profile.
  finishedJob("5a1e0f33c901", referenceReport(warehouseLights, "Sótano Rojo (Extended Mix).wav", { bpm: 125, lufs: -8.1, swing: 53.5, width: 0.42, tilt: 0.3, bars: [32, 16, 32, 16, 48, 32] }), 4),
  finishedJob("5a1e0f33c902", referenceReport(warehouseLights, "Ácido Tropical (Original Mix).mp3", { bpm: 126, lufs: -7.2, swing: 55.8, width: 0.51, tilt: -0.4, bars: [32, 32, 32, 24, 32, 32] }), 5),
  finishedJob("5a1e0f33c903", referenceReport(warehouseLights, "La Bodega (Dub).aiff", { bpm: 124, lufs: -9.4, swing: 51.2, width: 0.33, tilt: 0.7, bars: [16, 16, 48, 32, 48, 16] }), 6),
];

const peaksCache = new Map<string, Peaks>();
const notesCache = new Map<string, Notes>();

/** Only Warehouse Lights has demo audio: the rest show the player without it. */
const DEMO_AUDIO = "a1b2c3d4e5f6";
let demoStems: Record<Stem, string> | null = null;

// QA by ear: reviews seeded on Warehouse Lights and Paper Moon so the demo shows the feature.
const annotations = new Map<string, Annotations>([
  [
    "a1b2c3d4e5f6",
    {
      claims: {
        "tempo.bpm": { verdict: "ok", claimed: "124" },
        key: { verdict: "wrong", claimed: "G# minor", correction: "B major", note: "el bajo resuelve en B" },
        "groove.feel": { verdict: "ok", claimed: "binary" },
        "arrangement.section:3": { verdict: "ok", claimed: "breakdown, compás 65" },
        "arrangement.section:6": { verdict: "wrong", claimed: "breakdown, compás 145", correction: "build, compás 145" },
        "arrangement.transition:0": { verdict: "unsure", claimed: null, note: "se oye algo, pero no estoy seguro de que sea un riser" },
        "sound.sidechain": { verdict: "ok", claimed: "sí" },
      },
      genre: "tech house",
      free_notes: "Sidechain fuerte en el pad; el bajo respira con el kick.",
      analyzers: warehouseLights.analyzers,
      updated_at: iso(H),
    },
  ],
  [
    "c0ffee123456",
    {
      claims: {
        "tempo.bpm": { verdict: "ok", claimed: String(paperMoon.tempo?.bpm.value ?? "") },
        key: { verdict: "ok", claimed: paperMoon.key?.key.value ?? null },
        "groove.feel": { verdict: "ok", claimed: paperMoon.groove?.feel.value ?? null },
        "groove.swing_16": { verdict: "wrong", claimed: String(paperMoon.groove?.swing_16?.value ?? ""), correction: "56" },
        "patterns.best": { verdict: "ok", claimed: paperMoon.patterns?.best?.value ?? null },
      },
      genre: "tech house",
      free_notes: null,
      analyzers: paperMoon.analyzers,
      archived: [{ claim: "key", verdict: "wrong", correction: "C major" }, { claim: "pocket.role", verdict: "ok" }],
      updated_at: iso(2 * 24 * H),
    },
  ],
]);

function qaSummaryOf(docs: Annotations[]): QaSummary {
  const by = new Map<string, Record<Verdict, number>>();
  let songs = 0;
  let reviewed = 0;
  for (const d of docs) {
    const entries = Object.entries(d.claims);
    if (!entries.length) continue;
    songs++;
    for (const [id, r] of entries) {
      reviewed++;
      const g = claimGroup(id);
      const c = by.get(g) ?? { ok: 0, wrong: 0, unsure: 0 };
      c[r.verdict]++;
      by.set(g, c);
    }
  }
  const order = Object.keys(CLAIM_GROUP_LABEL);
  const by_claim = [...by.entries()]
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b))
    .map(([claim, c]) => ({ claim, label: CLAIM_GROUP_LABEL[claim] ?? claim, ...c, accuracy: c.ok + c.wrong ? c.ok / (c.ok + c.wrong) : null }));
  return { songs, reviewed, by_claim };
}

function tick(m: MockJob): void {
  const j = m.job;
  if ((j.status !== "running" && j.status !== "queued") || m.runStart === null) return;
  const p = Math.min(1, (Date.now() - m.runStart) / m.runMs);
  if (p < 0.03) {
    j.status = "queued";
    j.stage = "En cola";
  } else {
    j.status = "running";
  }
  j.progress = Math.round(p * 1000) / 1000;
  j.stage = [...STAGES].reverse().find(([at]) => p >= at)?.[1] ?? null;
  if (m.failWith && p > 0.5) {
    j.status = "error";
    j.error = m.failWith;
    j.finished_at = new Date().toISOString();
  } else if (p >= 1) {
    j.status = "done";
    j.stage = null;
    j.finished_at = new Date().toISOString();
  }
}

function find(id: string): MockJob {
  const m = jobs.find((x) => x.job.id === id);
  if (!m) throw new ApiError(say("That analysis does not exist.", "No existe ese análisis."), 404);
  tick(m);
  return m;
}

const mockReliability = (): ReliabilityRow[] => [
  { claim: "tempo.bpm", label: "Tempo", meaning: say("Gives the tempo a person would count", "Dice el tempo que contaría una persona"), basis: "songs", basis_text: say("Sample data", "Datos de ejemplo"), grade: "media", right: 0.81, near: 0.93, n: 210, genres: { pop: 0.95, blues: 0.6 }, levels: [] },
  { claim: "sound.sidechain", label: "Sidechain", meaning: say("Whether something ducks with the kick", "Si algo se agacha con el kick"), basis: "synthetic", basis_text: say("Sample data", "Datos de ejemplo"), grade: "sin medir", right: null, near: null, n: null, genres: {}, levels: [] },
];

const delay = (ms = 180) => new Promise((r) => setTimeout(r, ms));
const hex12 = () => Array.from({ length: 12 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
const clone = <T,>(x: T): T => structuredClone(x);

export const mockApi: Api = {
  mock: true,
  async health(): Promise<Health> {
    await delay(80);
    const queue = jobs.filter((m) => m.job.status === "queued" || m.job.status === "running").length;
    // sessionStorage "sd.mock.locked" = "1" shows the access page (the app open to the network); any key enters.
    const locked = sessionStorage.getItem("sd.mock.locked") === "1";
    return { version: "0.2.0-mock", separator: "demucs", device: "mps", queue, ...(locked ? { locked } : {}) };
  },
  async listJobs() {
    await delay();
    jobs.forEach(tick);
    return jobs
      .map((m) => ({ ...jobOut(m.job), ...(m.job.status === "done" ? summaryFields(m.report) : summaryFields(null)) }))
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  },
  async getJob(id) {
    await delay(60);
    return jobOut(find(id).job);
  },
  async createJob(file) {
    await delay(400);
    const report: SongReport = { ...warehouseLights, source: { ...warehouseLights.source, file: file.name } };
    const m: MockJob = {
      job: {
        id: hex12(),
        filename: file.name,
        status: "queued",
        stage: "En cola",
        progress: 0,
        created_at: new Date().toISOString(),
        finished_at: null,
        error: null,
        duration_s: null,
      },
      report,
      runStart: Date.now(),
      runMs: 30_000,
      failWith: null,
    };
    jobs.unshift(m);
    return jobOut(m.job);
  },
  async retryJob(id) {
    await delay();
    const m = find(id);
    Object.assign(m.job, { status: "queued", stage: "En cola", progress: 0, error: null, finished_at: null });
    m.runStart = Date.now();
    m.runMs = 25_000;
    return jobOut(m.job);
  },
  async deleteJob(id) {
    await delay();
    const i = jobs.findIndex((x) => x.job.id === id);
    if (i < 0) throw new ApiError(say("That analysis does not exist.", "No existe ese análisis."), 404);
    jobs.splice(i, 1);
  },
  async getReport(id) {
    await delay(250);
    const m = find(id);
    if (m.job.status !== "done" || !m.report) throw new ApiError(say("The analysis has not finished yet.", "El análisis aún no terminó."), 404);
    return clone(m.report);
  },
  async getPeaks(id) {
    await delay(120);
    const m = find(id);
    const r = m.report;
    if (m.job.status !== "done" || !r) return null;
    let p = peaksCache.get(id);
    if (!p) {
      p = synthPeaks(r.source.duration_s, r.tempo?.bpm.value ?? 124, r.tempo?.first_downbeat_s.value ?? 0, r.arrangement);
      // An "old" analysis without stems (HPSS-like) only gets the mix.
      if (!r.arrangement) p = { ...p, stems: { mix: p.stems.mix } };
      peaksCache.set(id, p);
    }
    return p;
  },
  async grooveApply(_id, file, amount) {
    await delay(700);
    const pct = Math.round(amount * 100);
    const note = say(`Demo mode: "${file.name}" would arrive here with the groove applied at ${pct}%.`, `Modo demo: aquí llegaría "${file.name}" con el groove aplicado al ${pct} %.`);
    return new Blob([note], { type: "text/plain" });
  },
  fileUrl(id, path) {
    const stem = /^stems\/(drums|bass|vocals|other)\.mp3$/.exec(path)?.[1] as Stem | undefined;
    if (id !== DEMO_AUDIO || !stem) return null;
    demoStems ??= synthStems(warehouseLights);
    return demoStems[stem];
  },
  async enter() {
    sessionStorage.removeItem("sd.mock.locked");
  },
  async reliability() {
    await delay();
    return mockReliability();
  },
  bundleUrl: () => null,
  async getAnnotations(id) {
    await delay(120);
    const m = find(id);
    return clone(annotations.get(id) ?? { claims: {}, genre: null, free_notes: null, analyzers: m.report?.analyzers ?? {} });
  },
  async putAnnotations(id, doc) {
    await delay(220);
    const m = find(id);
    const analyzers = m.report?.analyzers ?? {};
    if (doc.analyzers && JSON.stringify(doc.analyzers) !== JSON.stringify(analyzers)) throw new ApiError(say("The track was analyzed again.", "El tema se volvió a analizar."), 409);
    annotations.set(id, { ...clone(doc), analyzers, archived: annotations.get(id)?.archived, updated_at: new Date().toISOString() });
  },
  async qaSummary() {
    await delay(200);
    return qaSummaryOf([...annotations.entries()].filter(([id]) => jobs.some((m) => m.job.id === id)).map(([, d]) => d));
  },
  goldenYamlUrl: () => null,
  goldenZipUrl: () => null,
  async compare(a, refs) {
    await delay(300);
    if (!refs.length || refs.length > 20 || refs.includes(a) || new Set(refs).size !== refs.length) throw new ApiError(say("Pick different tracks.", "Elige temas distintos."), 422);
    const [mine, ...others] = [a, ...refs].map((id) => {
      const { job, report } = find(id);
      if (job.status !== "done" || !report) throw new ApiError(say("The analysis has not finished yet.", "El análisis todavía no termina."), 404);
      return { job, report };
    });
    return buildComparison(mine, others);
  },
  async getRecipe(id) {
    await delay(220);
    const m = find(id);
    // Old analyses have no recipe, so the demo also shows that state.
    if (m.job.status !== "done" || !m.report?.arrangement) throw new ApiError(say("This analysis has no recipe.", "Este análisis no tiene receta."), 404);
    return buildRecipe(m.report);
  },
  async getNotes(id) {
    await delay(200);
    const m = find(id);
    if (m.job.status !== "done" || !m.report) throw new ApiError(say("The analysis has not finished yet.", "El análisis todavía no termina."), 404);
    let n = notesCache.get(id);
    if (!n) notesCache.set(id, (n = synthNotes(m.report)));
    return clone(n);
  },
};
