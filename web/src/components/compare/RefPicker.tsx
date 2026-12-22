import { useId, useRef, useState } from "react";
import type { JobSummary } from "../../api/types";
import { MAX_REFERENCES } from "../../lib/compare";
import { bpm, keyName, trackTitle } from "../../lib/format";
import { Icon } from "../common/Icon";
import { t } from "../../i18n";

interface Props {
  /** Finished tracks. */
  jobs: JobSummary[];
  /** Selected references, in the order they were picked. */
  refs: string[];
  /** The producer's own track, which cannot be its own reference. */
  own: string;
  onChange: (refs: string[]) => void;
}

const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** References as removable chips, plus a searchable list to add more. */
export function RefPicker({ jobs, refs, own, onChange }: Props) {
  const id = useId();
  const [open, setOpen] = useState(refs.length === 0);
  const [query, setQuery] = useState("");
  const toggle = useRef<HTMLButtonElement>(null);
  const full = refs.length >= MAX_REFERENCES;
  const options = jobs.filter((j) => j.id !== own);
  const words = plain(query).split(/\s+/).filter(Boolean);
  const found = options.filter((j) => words.every((w) => plain(j.filename).includes(w)));
  const chosen = refs.flatMap((r) => jobs.find((j) => j.id === r) ?? []);

  const close = () => {
    setOpen(false);
    toggle.current?.focus();
  };

  return (
    <div className="field refs" role="group" aria-labelledby={`${id}-label`} onKeyDown={(e) => open && e.key === "Escape" && close()}>
      <span className="field__label" id={`${id}-label`}>
        {refs.length > 1 ? t("refs.labelN", { n: refs.length }) : t("refs.label")}
      </span>
      <div className="refs__box">
        {chosen.length > 0 && (
          <ul className="refs__chips">
            {chosen.map((j) => (
              <li key={j.id} className="refs__chip">
                <span className="refs__chip-name" title={trackTitle(j.filename)}>
                  {trackTitle(j.filename)}
                </span>
                <button
                  type="button"
                  className="refs__remove"
                  aria-label={t("refs.remove", { name: trackTitle(j.filename) })}
                  title={t("refs.removeTitle")}
                  onClick={() => {
                    onChange(refs.filter((r) => r !== j.id));
                    toggle.current?.focus();
                  }}
                >
                  <Icon name="close" size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
        <button ref={toggle} type="button" className="btn btn--ghost btn--sm refs__toggle" aria-expanded={open} aria-controls={`${id}-list`} onClick={() => setOpen((v) => !v)}>
          <Icon name={open ? "minus" : "plus"} size={16} /> {open ? t("refs.closeList") : refs.length ? t("refs.addAnother") : t("refs.choose")}
        </button>
      </div>
      <div className="refs__panel" id={`${id}-list`} hidden={!open}>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("refs.search")} aria-label={t("refs.searchLabel")} />
        <ul className="refs__list">
          {found.map((j) => {
            const on = refs.includes(j.id);
            return (
              <li key={j.id}>
                <label className="refs__option">
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={full && !on}
                    onChange={() => onChange(on ? refs.filter((r) => r !== j.id) : [...refs, j.id])}
                  />
                  <span className="refs__name">{trackTitle(j.filename)}</span>
                  <span className="muted readout refs__meta">{[j.bpm != null && bpm(j.bpm), j.key && keyName(j.key)].filter(Boolean).join(", ")}</span>
                </label>
              </li>
            );
          })}
        </ul>
        {!found.length && <p className="muted refs__note">{query ? t("library.noMatch", { query }) : t("refs.noOthers")}</p>}
        <p className="muted refs__note" role="status">
          {full ? t("refs.max", { n: MAX_REFERENCES }) : t("refs.hint")}
        </p>
      </div>
    </div>
  );
}
