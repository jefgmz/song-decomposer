import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "../../api";
import type { Verdict } from "../../api/types";
import { VERDICT_NAME, correctionLabel } from "../../lib/claims";
import { scrollBehavior } from "../../lib/dom";
import { time } from "../../lib/format";
import { useQa, useQaSnapshot } from "../../qa/context";
import type { SaveState } from "../../qa/store";
import { describeError } from "../common/ErrorState";
import { Icon } from "../common/Icon";
import { ProgressBar } from "../common/ProgressBar";
import { Panel } from "../analysis/shared";
import type { MsgKey } from "../../i18n";
import { t, tn } from "../../i18n";

/** Suggestions for the free genre field. */
const genres = () => ["tech house", "house", "techno", "rock", "pop", "reggae", t("qa.genreUrban")];

/** Focuses the <Review> of a claim and flashes it. */
function flash(el: HTMLElement): void {
  el.scrollIntoView({ behavior: scrollBehavior(), block: "center" });
  el.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
  el.classList.remove("review--flash");
  void el.offsetWidth;
  el.classList.add("review--flash");
}

const STATE_TEXT: Partial<Record<SaveState, MsgKey>> = {
  pending: "qa.saving",
  saving: "qa.saving",
  saved: "qa.saved",
};

/** The switch of review mode, with how much is reviewed and whether it is saved. */
export function ReviewToggle({ onToggle }: { onToggle: () => void }) {
  const qa = useQa();
  const snap = useQaSnapshot();
  if (!qa || snap.state === "loading" || snap.state === "unavailable") return null;
  const done = qa.claims.filter((c) => snap.doc.claims[c.id]).length;
  return (
    <span className="review-toggle">
      {snap.state === "error" ? (
        <span role="alert" className="review-toggle__error">
          {t("qa.notSaved")}{" "}
          <button type="button" className="linkbtn" onClick={() => void qa.store.flush()}>
            {t("common.retry")}
          </button>
        </span>
      ) : (
        <span className="review-toggle__save" aria-live="polite">
          {STATE_TEXT[snap.state] ? t(STATE_TEXT[snap.state]!) : ""}
        </span>
      )}
      <button
        type="button"
        className={qa.reviewing ? "btn btn--sm btn--on" : "btn btn--sm"}
        aria-pressed={qa.reviewing}
        onClick={onToggle}
        title={t("qa.toggleTitle")}
      >
        <Icon name="ear" size={16} />
        {t("qa.toggle")}
        {(done > 0 || qa.reviewing) && (
          <span className="readout review-toggle__n">
            {done}/{qa.claims.length}
          </span>
        )}
      </button>
    </span>
  );
}

export function QaPanel({ jobId }: { jobId: string }) {
  const qa = useQa();
  const snap = useQaSnapshot();

  if (!qa) return null;
  if (snap.state === "loading") return <p className="muted" aria-busy="true">{t("qa.loading")}</p>;
  if (snap.state === "unavailable") {
    const e = snap.error;
    const missing = e instanceof ApiError && (e.status === 404 || e.status === 405);
    return (
      <Panel title={t("qa.title")}>
        {missing ? (
          <>
            <p>{t("qa.unsupported")}</p>
            <p className="muted">{t("qa.unsupportedHelp")}</p>
          </>
        ) : (
          <>
            <p>{t("qa.loadFailed")}</p>
            <p className="muted">
              {describeError(e).title}. {describeError(e).detail}
            </p>
            <button type="button" className="btn btn--sm" onClick={() => void qa.store.load()}>
              <Icon name="retry" size={15} /> {t("common.retry")}
            </button>
          </>
        )}
      </Panel>
    );
  }

  const { claims, doc } = { claims: qa.claims, doc: snap.doc };
  const reviewed = claims.filter((c) => doc.claims[c.id]);
  const pending = claims.filter((c) => !doc.claims[c.id]);
  // Reviews of claims this report no longer makes (re-analyzed track): still listed, without a jump.
  const orphans = Object.keys(doc.claims).filter((id) => !qa.byId.has(id));
  const count = (v: Verdict) => Object.values(doc.claims).filter((r) => r.verdict === v).length;
  const archived = doc.archived?.length ?? 0;
  const yaml = api.goldenYamlUrl(jobId);

  return (
    <div className="grid">
      <Panel title={t("qa.yourReview")} className="span-8 qa">
        <div className="qa__progress">
          <p>
            {tn("qa.progress", {
              done: <strong className="readout qa__big">{reviewed.length}</strong>,
              total: <span className="readout">{claims.length}</span>,
            })}
          </p>
          <ProgressBar value={claims.length ? reviewed.length / claims.length : 0} label={t("qa.progressLabel")} />
          <ul className="qa__counts">
            <li className="qa__count qa__count--ok">
              <span aria-hidden="true">✓</span> {t("qa.countOk", { n: count("ok") })}
            </li>
            <li className="qa__count qa__count--wrong">
              <span aria-hidden="true">✗</span> {t("qa.countWrong", { n: count("wrong") })}
            </li>
            <li className="qa__count qa__count--unsure">
              <span aria-hidden="true">?</span> {t("qa.countUnsure", { n: count("unsure") })}
            </li>
          </ul>
        </div>

        {archived > 0 && (
          <p className="muted qa__archived">
            {t("qa.archived", { n: archived })}
          </p>
        )}

        <MetaFields />

        {reviewed.length + orphans.length > 0 ? (
          <>
            <h4 className="subhead">{t("qa.reviewed")}</h4>
            <div className="table-scroll" role="region" aria-label={t("qa.reviewed")} tabIndex={0}>
            <table className="table qa__list">
              <thead>
                <tr>
                  <th scope="col">{t("qa.colClaim")}</th>
                  <th scope="col">{t("qa.colReport")}</th>
                  <th scope="col">{t("qa.colYou")}</th>
                  <th scope="col">{t("qa.colFix")}</th>
                  <th scope="col">
                    <span className="visually-hidden">{t("qa.colActions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {reviewed.map((c) => {
                  const r = doc.claims[c.id];
                  return (
                    <tr key={c.id}>
                      <td>{c.label}</td>
                      <td className="muted">{c.claimedLabel}</td>
                      <td>
                        <span className={`verdict verdict--${r.verdict}`}>{VERDICT_NAME[r.verdict]}</span>
                      </td>
                      <td>
                        {r.correction && <strong>{correctionLabel(c, r.correction)}</strong>}
                        {r.correction && r.note && <br />}
                        {r.note && <span className="muted">{r.note}</span>}
                        {!r.correction && !r.note && <span className="faint">–</span>}
                      </td>
                      <td className="qa__acts">
                        {c.listenFrom != null && (
                          <button type="button" className="btn btn--ghost btn--sm btn--icon" onClick={() => qa.listen(c.listenFrom!)} aria-label={t("qa.listenClaim", { label: c.label, time: time(c.listenFrom) })} title={t("qa.listenFrom", { time: time(c.listenFrom) })}>
                            <Icon name="play" size={13} />
                          </button>
                        )}
                        <button type="button" className="btn btn--ghost btn--sm" onClick={() => qa.reveal(c.id, flash)}>
                          {t("qa.see")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
                {orphans.map((id) => {
                  const r = doc.claims[id];
                  return (
                    <tr key={id} className="is-low">
                      <td>
                        {id} <span className="faint">{t("qa.gone")}</span>
                      </td>
                      <td className="muted">{r.claimed ?? "–"}</td>
                      <td>
                        <span className={`verdict verdict--${r.verdict}`}>{VERDICT_NAME[r.verdict]}</span>
                      </td>
                      <td>{[r.correction, r.note].filter(Boolean).join(" · ") || "–"}</td>
                      <td />
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
          </>
        ) : (
          <p className="muted qa__none">{t("qa.none")}</p>
        )}

        {pending.length > 0 && (
          <>
            <h4 className="subhead">{t("qa.left")}</h4>
            <ul className="qa__pending">
              {pending.map((c) => (
                <li key={c.id}>
                  <button type="button" className="qa__chip" onClick={() => qa.reveal(c.id, flash)}>
                    {c.label}
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}

        <div className="qa__foot">
          <a
            className="btn"
            href={yaml ?? undefined}
            download
            aria-disabled={yaml && reviewed.length ? undefined : "true"}
            onClick={(e) => (!yaml || !reviewed.length) && e.preventDefault()}
            title={!yaml ? t("bundle.demo") : reviewed.length ? t("qa.yamlTitle") : t("qa.yamlNeedOne")}
          >
            <Icon name="download" size={16} /> {t("qa.downloadYaml")}
          </a>
          <Link to="/qa" className="muted">
            {t("qa.seeAccuracy")}
          </Link>
        </div>
      </Panel>

      <Panel title={t("qa.howTo")} className="span-4 qa-guide">
        <ol className="qa-guide__steps">
          <li>{tn("qa.step1", { b: <strong>{t("qa.step1b")}</strong> })}</li>
          <li>{tn("qa.step2", { b: <strong>{t("qa.step2b")}</strong>, icon: <Icon name="play" size={11} /> })}</li>
          <li>
            {tn("qa.step3", {
              b: <strong>{t("qa.step3b")}</strong>,
              ok: <span className="verdict verdict--ok">✓</span>,
              wrong: <span className="verdict verdict--wrong">✗</span>,
              unsure: <span className="verdict verdict--unsure">?</span>,
            })}
          </li>
          <li>{t("qa.step4")}</li>
        </ol>
        <p className="muted qa-guide__why">{t("qa.why")}</p>
      </Panel>
    </div>
  );
}

/** Genre and free notes, saved with the same debounce as the reviews. */
function MetaFields() {
  const qa = useQa()!;
  const snap = useQaSnapshot();
  const [genre, setGenre] = useState(snap.doc.genre ?? "");
  const [notes, setNotes] = useState(snap.doc.free_notes ?? "");
  // Pick up the server copy if it arrives after mount.
  useEffect(() => {
    setGenre(snap.doc.genre ?? "");
    setNotes(snap.doc.free_notes ?? "");
    // Only when the loaded document changes identity from outside (load), not on every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snap.state === "idle"]);

  return (
    <div className="qa__meta">
      <label className="field">
        <span className="field__label">{t("qa.genre")}</span>
        <input
          type="text"
          list="qa-genres"
          value={genre}
          placeholder="tech house"
          onChange={(e) => {
            setGenre(e.target.value);
            qa.store.setMeta({ genre: e.target.value.trim() || null, free_notes: notes || null });
          }}
        />
        <datalist id="qa-genres">
          {genres().map((g) => (
            <option key={g} value={g} />
          ))}
        </datalist>
      </label>
      <label className="field qa__notes">
        <span className="field__label">{t("qa.freeNotes")}</span>
        <textarea
          rows={3}
          value={notes}
          placeholder={t("qa.freeNotesPlaceholder")}
          onChange={(e) => {
            setNotes(e.target.value);
            qa.store.setMeta({ genre: genre.trim() || null, free_notes: e.target.value || null });
          }}
        />
      </label>
    </div>
  );
}
