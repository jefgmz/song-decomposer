import { LANGS, LANG_NAME, useT } from "../../i18n";

/** "EN · ES": two pressed-state buttons. The choice is remembered and reloads what the app wrote in the other language. */
export function LangSwitch({ className }: { className?: string }) {
  const { t, lang, setLang } = useT();
  return (
    <div className={className ? `langswitch ${className}` : "langswitch"} role="group" aria-label={t("lang.label")}>
      {LANGS.map((l, i) => (
        <span key={l} className="langswitch__item">
          {i > 0 && (
            <span className="langswitch__sep" aria-hidden="true">
              ·
            </span>
          )}
          <button
            type="button"
            className={l === lang ? "langswitch__btn langswitch__btn--on" : "langswitch__btn"}
            aria-pressed={l === lang}
            aria-label={LANG_NAME[l]}
            lang={l}
            title={LANG_NAME[l]}
            onClick={() => setLang(l)}
          >
            {l.toUpperCase()}
          </button>
        </span>
      ))}
    </div>
  );
}
