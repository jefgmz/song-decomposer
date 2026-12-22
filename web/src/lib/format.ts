// Number / time formatting in the current language: "8.4" or "8,4", real minus sign (−), "2:31", "124 BPM",
// "−8.4 LUFS". Units are joined with a non-breaking space.
import { getLang, locale, t } from "../i18n";

const MINUS = "−";

const nfCache = new Map<string, Intl.NumberFormat>();
function nf(min: number, max: number): Intl.NumberFormat {
  const k = `${locale()}:${min}:${max}`;
  let f = nfCache.get(k);
  if (!f) {
    f = new Intl.NumberFormat(locale(), { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping: false });
    nfCache.set(k, f);
  }
  return f;
}

/** Number with the language's decimal mark and a typographic minus. `signed` adds "+" to positives. */
export function num(x: number, decimals = 1, opts: { signed?: boolean; trim?: boolean } = {}): string {
  if (!Number.isFinite(x)) return "–";
  const s = nf(opts.trim ? 0 : decimals, decimals).format(Math.abs(x));
  const zero = Number(s.replace(",", ".")) === 0;
  const sign = x < 0 && !zero ? MINUS : opts.signed && !zero ? "+" : "";
  return sign + s;
}

/** "2:31" (or "1:02:05" for long files). */
export function time(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export const bpm = (x: number) => `${num(x, 1, { trim: true })}\u00a0BPM`;
export const lufs = (x: number) => `${num(x, 1)}\u00a0LUFS`;
export const db = (x: number, decimals = 1) => `${num(x, decimals, { signed: true })}\u00a0dB`;
export const ms = (x: number, decimals = 1, signed = true) => `${num(x, decimals, { signed })}\u00a0ms`;
/** "87 %" in Spanish, "87%" in English. */
const percent = (s: string) => (getLang() === "es" ? `${s}\u00a0%` : `${s}%`);
export const pct = (fraction: number, decimals = 0) => percent(num(fraction * 100, decimals));
export const pctValue = (value: number, decimals = 1) => percent(num(value, decimals));

export function hz(x: number): string {
  if (x >= 1000) return `${num(x / 1000, x >= 10000 ? 0 : 1, { trim: true })}\u00a0kHz`;
  return `${num(x, 0)}\u00a0Hz`;
}

const dateCache = new Map<string, Intl.DateTimeFormat>();
function dateFmt(withYear: boolean): Intl.DateTimeFormat {
  const k = `${locale()}:${withYear}`;
  let f = dateCache.get(k);
  if (!f) {
    f = new Intl.DateTimeFormat(
      locale(),
      withYear ? { day: "numeric", month: "short", year: "numeric" } : { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" },
    );
    dateCache.set(k, f);
  }
  return f;
}

/** "3 min ago", "today, 3:10 PM", "Dec 12, 06:02 PM" (and the same in Spanish). */
export function when(isoString: string, now = Date.now()): string {
  const d = new Date(isoString);
  const ms = d.getTime();
  if (Number.isNaN(ms)) return "";
  const diff = (now - ms) / 1000;
  if (diff < 60) return t("when.justNow");
  if (diff < 3600) return t("when.minutesAgo", { n: Math.floor(diff / 60) });
  const today = new Date(now);
  if (d.toDateString() === today.toDateString()) {
    return t("when.today", { time: d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" }) });
  }
  return dateFmt(d.getFullYear() !== today.getFullYear()).format(d);
}

/** Strips the extension: "Warehouse Lights (Club Mix).mp3" → "Warehouse Lights (Club Mix)". */
export function trackTitle(filename: string): string {
  return filename.replace(/\.[a-z0-9]{2,5}$/i, "");
}

/**
 * The song's name apart from what DJs and stores add around it:
 * "1A - Paper Moon (Original Mix).mp3" → { name: "Paper Moon", version: "Original Mix" }.
 */
export function splitTitle(filename: string): { name: string; version: string | null } {
  const full = trackTitle(filename);
  const bare = full.replace(/^\s*(?:\d{1,2}[ABab]|\d{1,3})\s*[-–_.]\s*(?=\S)/, "");
  const m = /^(.*\S)\s*[([]([^()[\]]+)[)\]]\s*$/.exec(bare);
  return m ? { name: m[1], version: m[2] } : { name: bare || full, version: null };
}

/** "G# minor" → "G♯ minor" / "G♯ menor". */
export function keyName(key: string): string {
  const [note, mode] = key.split(" ");
  const n = (note ?? key).replace("#", "♯").replace(/^([A-G])b$/, "$1♭");
  const word = mode === "minor" ? t("key.minor") : mode === "major" ? t("key.major") : mode;
  return mode ? `${n} ${word}` : n;
}

export function noteName(n: string): string {
  return n.replace("#", "♯");
}
