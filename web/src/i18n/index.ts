// UI text in English and Spanish, with no dependency.
//
//   const { t, lang } = useT();          // in a component (re-renders when the language changes)
//   t("library.title")                    // "Your tracks" / "Tus temas"
//   t("library.skipped", { n: 3 })        // interpolation; plural when the message has one/other
//   tn("notFound.body", { link: <Link/> }) // placeholders filled with React nodes
//
// Add a string: put its key in en.ts (the source of keys) and the same key in es.ts; a key missing in
// either one is a type error. `t` also works outside components: it reads the current language.
import { Fragment, createElement, useSyncExternalStore } from "react";
import type { ReactNode } from "react";
import { en } from "./en";
import type { Message, MsgKey } from "./en";
import { es } from "./es";

export type { MsgKey } from "./en";
export type Lang = "en" | "es";
export const LANGS: readonly Lang[] = ["en", "es"];
/** Each language in its own words (the switch shows them untranslated). */
export const LANG_NAME: Record<Lang, string> = { en: "English", es: "Español" };

const DICTS: Record<Lang, Record<MsgKey, Message>> = { en, es };
const LOCALES: Record<Lang, string> = { en: "en-US", es: "es-ES" };
const STORAGE_KEY = "lang";

const isLang = (v: unknown): v is Lang => v === "en" || v === "es";

function initial(): Lang {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (isLang(stored)) return stored;
  } catch {
    /* private mode: fall back to the browser */
  }
  const nav = typeof navigator !== "undefined" ? (navigator.language ?? "") : "";
  return nav.toLowerCase().startsWith("es") ? "es" : "en";
}

let current: Lang = initial();
const listeners = new Set<() => void>();

function syncDocument(): void {
  if (typeof document !== "undefined") document.documentElement.lang = current;
}
syncDocument();

export function getLang(): Lang {
  return current;
}

/** BCP 47 locale of the current language, for Intl formatting. */
export function locale(): string {
  return LOCALES[current];
}

export function setLang(lang: Lang): void {
  if (lang === current) return;
  current = lang;
  try {
    localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* it just will not be remembered */
  }
  syncDocument();
  listeners.forEach((l) => l());
}

export function subscribeLang(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** The current language; the component re-renders when it changes. */
export function useLang(): Lang {
  return useSyncExternalStore(subscribeLang, getLang);
}

export type Params = Record<string, string | number>;

const pluralCache = new Map<string, Intl.PluralRules>();
function pluralRules(): Intl.PluralRules {
  let r = pluralCache.get(current);
  if (!r) {
    r = new Intl.PluralRules(LOCALES[current]);
    pluralCache.set(current, r);
  }
  return r;
}

function raw(key: MsgKey, n: unknown): string {
  const msg: Message | undefined = DICTS[current][key] ?? DICTS.en[key];
  if (msg === undefined) return key;
  if (typeof msg === "string") return msg;
  const count = typeof n === "number" ? n : Number(n);
  if (count === 0 && msg.zero !== undefined) return msg.zero;
  return pluralRules().select(count) === "one" ? msg.one : msg.other;
}

/** The message in the current language, with {placeholders} filled in. A plural message picks its form by `n`. */
export function t(key: MsgKey, params?: Params): string {
  const text = raw(key, params?.n);
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (m, name: string) => (name in params ? String(params[name]) : m));
}

/** Like `t`, but placeholders may be React nodes (links, emphasis, controls). */
export function tn(key: MsgKey, params: Record<string, ReactNode>): ReactNode {
  const text = raw(key, params.n);
  const parts = text.split(/\{(\w+)\}/g);
  return createElement(
    Fragment,
    null,
    ...parts.map((p, i) => createElement(Fragment, { key: i }, i % 2 === 1 ? (p in params ? params[p] : `{${p}}`) : p)),
  );
}

/**
 * A record whose values are messages, read in the current language each time
 * (`labels({ drums: "stem.drums" }).drums`). For vocabularies used like plain records.
 */
export function labels<K extends string>(map: Record<K, MsgKey>): Readonly<Record<K, string>> {
  const out = {} as Record<K, string>;
  for (const k of Object.keys(map) as K[]) Object.defineProperty(out, k, { enumerable: true, get: () => t(map[k]) });
  return out;
}

/** `t`, `tn` and the language, for components. Using it subscribes the component to language changes. */
export function useT(): { t: typeof t; tn: typeof tn; lang: Lang; setLang: typeof setLang } {
  const lang = useLang();
  return { t, tn, lang, setLang };
}
