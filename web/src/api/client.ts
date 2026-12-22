import { getLang, t } from "../i18n";
import { withReferences } from "../lib/compare";
import type { ComparisonResponse } from "../lib/compare";
import type { Annotations, Comparison, Health, Job, JobSummary, Notes, Peaks, QaSummary, Recipe, ReliabilityRow, SongReport } from "./types";

/** Everything the UI needs from the backend. The HTTP client and the mock both implement it. */
export interface Api {
  readonly mock: boolean;
  health(): Promise<Health>;
  /** Exchanges the access key for a session cookie (only when the app is open to the network). */
  enter(key: string): Promise<void>;
  listJobs(): Promise<JobSummary[]>;
  getJob(id: string): Promise<Job>;
  createJob(file: File): Promise<Job>;
  retryJob(id: string): Promise<Job>;
  deleteJob(id: string): Promise<void>;
  getReport(id: string): Promise<SongReport>;
  getPeaks(id: string): Promise<Peaks | null>;
  grooveApply(id: string, file: File, amount: number): Promise<Blob>;
  /** URL of an artifact (`drums.mid`, `stems/bass.mp3`...), or null when it cannot be served (mock). */
  fileUrl(id: string, path: string): string | null;
  bundleUrl(id: string): string | null;

  // QA by ear (docs/api.md §3)
  /** The track's annotations; an empty document when there are none yet. */
  getAnnotations(id: string): Promise<Annotations>;
  /** Replaces the whole document. */
  putAnnotations(id: string, doc: Annotations): Promise<void>;
  qaSummary(): Promise<QaSummary>;
  /** What each kind of claim is worth, measured on music with known answers. */
  reliability(): Promise<ReliabilityRow[]>;
  /** Download URL of the track's golden.yaml, or null when it cannot be served (mock). */
  goldenYamlUrl(id: string): string | null;
  goldenZipUrl(): string | null;

  // Reference comparison and recipe (docs/api.md §4)
  /** `a` is the producer's track, `refs` the 1-20 references. */
  compare(a: string, refs: string[]): Promise<Comparison>;
  getRecipe(id: string): Promise<Recipe>;

  /** Transcribed notes for the piano roll (docs/api.md §5). */
  getNotes(id: string): Promise<Notes>;
}

/** Fired when the session ended (or the app restarted with another key): the page goes back to the key. */
export const LOCKED_EVENT = "sd:locked";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
  /** True when the backend could not be reached at all. */
  get offline(): boolean {
    return this.status === 0;
  }
}

/** FastAPI's answer for a route it does not know: the backend is older than this UI. */
export function isMissingEndpoint(e: unknown): boolean {
  return e instanceof ApiError && (e.status === 405 || (e.status === 404 && e.message === "Not Found"));
}

const BASE = "/api";

/**
 * Adds `lang=<current language>`: the backend writes every sentence (report, recipe, comparison, errors, the
 * DAW bundle, golden.yaml) in that language, English by default.
 */
export function withLang(url: string): string {
  return `${url}${url.includes("?") ? "&" : "?"}lang=${getLang()}`;
}

/** Audio is the same in every language: its URL stays put, so switching language does not restart the player. */
const AUDIO = /\.(mp3|flac|wav|ogg|m4a|aiff?)$/i;

async function request(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(withLang(BASE + path), init);
  } catch {
    throw new ApiError(t("error.connect"), 0);
  }
  if (!res.ok) {
    if (res.status === 401 && path !== "/access") window.dispatchEvent(new Event(LOCKED_EVENT));
    const text = await res.text().catch(() => "");
    let detail = text.trim().slice(0, 300) || `${res.status} ${res.statusText}`;
    try {
      const body: unknown = JSON.parse(text);
      if (body && typeof body === "object" && "detail" in body) {
        const d = (body as { detail: unknown }).detail;
        if (typeof d === "string") detail = d;
      }
    } catch {
      /* body was not JSON */
    }
    // A dev proxy (Vite) or reverse proxy answers 502/503/504, or an empty 500, when the backend is down.
    const unreachable = res.status === 502 || res.status === 503 || res.status === 504 || (res.status === 500 && !text.trim());
    throw new ApiError(detail, unreachable ? 0 : res.status);
  }
  return res;
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await request(path, init);
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export const httpApi: Api = {
  mock: false,
  health: () => json<Health>("/health"),
  enter: async (key) => {
    await request("/access", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) });
  },
  listJobs: () => json<JobSummary[]>("/jobs"),
  getJob: (id) => json<Job>(`/jobs/${enc(id)}`),
  createJob: (file) => {
    const body = new FormData();
    body.append("file", file);
    return json<Job>("/jobs", { method: "POST", body });
  },
  retryJob: (id) => json<Job>(`/jobs/${enc(id)}/retry`, { method: "POST" }),
  deleteJob: async (id) => {
    await request(`/jobs/${enc(id)}`, { method: "DELETE" });
  },
  getReport: (id) => json<SongReport>(`/jobs/${enc(id)}/report`),
  getPeaks: async (id) => {
    try {
      return await json<Peaks>(`/jobs/${enc(id)}/files/peaks.json`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },
  grooveApply: async (id, file, amount) => {
    const body = new FormData();
    body.append("file", file);
    body.append("amount", String(amount));
    const res = await request(`/jobs/${enc(id)}/groove-apply`, { method: "POST", body });
    return res.blob();
  },
  fileUrl: (id, path) => {
    const url = `${BASE}/jobs/${enc(id)}/files/${path.split("/").map(enc).join("/")}`;
    return AUDIO.test(path) ? url : withLang(url);
  },
  bundleUrl: (id) => withLang(`${BASE}/jobs/${enc(id)}/bundle.zip`),
  getAnnotations: (id) => json<Annotations>(`/jobs/${enc(id)}/annotations`),
  putAnnotations: async (id, doc) => {
    await request(`/jobs/${enc(id)}/annotations`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(doc),
    });
  },
  reliability: async () => (await json<{ claims: ReliabilityRow[] }>("/reliability")).claims,
  qaSummary: () => json<QaSummary>("/qa/summary"),
  goldenYamlUrl: (id) => withLang(`${BASE}/jobs/${enc(id)}/golden.yaml`),
  goldenZipUrl: () => withLang(`${BASE}/qa/golden.zip`),
  compare: async (a, refs) => withReferences(await json<ComparisonResponse>(`/compare?a=${enc(a)}&b=${refs.map(enc).join(",")}`)),
  getRecipe: (id) => json<Recipe>(`/jobs/${enc(id)}/recipe`),
  getNotes: (id) => json<Notes>(`/jobs/${enc(id)}/notes`),
};
