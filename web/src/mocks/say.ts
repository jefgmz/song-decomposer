import { getLang } from "../i18n";

/** Like the backend's i18n.t(): the mock "server" answers in the language the UI asks for. */
export function say(en: string, es: string): string {
  return getLang() === "es" ? es : en;
}
