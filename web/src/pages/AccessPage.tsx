import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api";
import { describeError } from "../components/common/ErrorState";
import { BrandMark } from "../components/AppHeader";
import { LangSwitch } from "../components/common/LangSwitch";
import { useT } from "../i18n";

/** The key in the address the app opened by itself: `/#clave=…` (or `/#key=…`). It never reaches the server or the history. */
function takeKeyFromAddress(): string | null {
  const m = /^#(?:clave|key)=(.+)$/.exec(window.location.hash);
  if (!m) return null;
  history.replaceState(null, "", window.location.pathname + "#/");
  try {
    return decodeURIComponent(m[1]);
  } catch {
    return null;
  }
}

/** Shown instead of the app when it is open to the network and this browser has no session yet. */
export function AccessPage({ onEnter }: { onEnter: () => void }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tried = useRef(false);
  const { t, lang } = useT();

  const enter = async (value: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.enter(value);
      onEnter();
    } catch (e) {
      setError(describeError(e).detail);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    const fromAddress = takeKeyFromAddress();
    if (fromAddress) void enter(fromAddress);
    // Once, on arrival.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    document.title = t("access.docTitle");
  }, [t, lang]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (key.trim()) void enter(key);
  };

  return (
    <main className="access">
      <LangSwitch className="access__lang" />
      <form className="access__form" onSubmit={submit}>
        <BrandMark size={40} />
        <h1 className="access__title">{t("access.title")}</h1>
        <p className="muted" id="access-help">
          {t("access.help")}
        </p>
        <label className="field">
          <span className="field__label">{t("access.key")}</span>
          <input
            type="text"
            className="access__input"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder="XXXX-XXXX-XXXX"
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            autoFocus
            aria-describedby="access-help"
            aria-invalid={error ? true : undefined}
          />
        </label>
        {error && (
          <p className="access__error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn--primary" disabled={busy || !key.trim()}>
          {busy ? t("access.entering") : t("access.enter")}
        </button>
      </form>
    </main>
  );
}
