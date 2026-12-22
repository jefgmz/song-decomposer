import { useEffect, useId, useMemo, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, isMissingEndpoint } from "../api";
import type { Comparison, JobSummary } from "../api/types";
import { useAbPlayer } from "../audio/useAbPlayer";
import { Panel, inlineMarkdown } from "../components/analysis/shared";
import { ErrorState } from "../components/common/ErrorState";
import { Icon } from "../components/common/Icon";
import { AbDeck } from "../components/compare/AbDeck";
import { ArrangementOverlay } from "../components/compare/ArrangementOverlay";
import { RefPicker } from "../components/compare/RefPicker";
import { RowsTable, rowId } from "../components/compare/RowsTable";
import { SpectrumCompare } from "../components/compare/SpectrumCompare";
import { useAsync, useInterval } from "../hooks/useAsync";
import { useStickyHeight } from "../hooks/useStickyHeight";
import { MAX_REFERENCES, sharedSections } from "../lib/compare";
import { scrollBehavior } from "../lib/dom";
import { bpm, trackTitle } from "../lib/format";
import { readStored, writeStored } from "../lib/storage";
import { t, tn, useT } from "../i18n";

const isActive = (j: JobSummary) => j.status === "queued" || j.status === "running";

const LAST_REFS = "sd.compare.refs";
const isIds = (v: unknown): v is string[] => Array.isArray(v) && v.every((x) => typeof x === "string");

/** #/comparar?a=<your track>&b=<reference>,<reference>…: the selection lives in the URL, so it can be linked. */
export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const jobs = useAsync(() => api.listJobs(), "jobs");
  const { lang } = useT();
  useEffect(() => {
    document.title = t("cmp.docTitle");
  }, [lang]);

  const all = jobs.data;
  const done = useMemo(() => (all ?? []).filter((j) => j.status === "done"), [all]);
  const running = (all ?? []).filter(isActive).length;
  useInterval(() => jobs.reload(), 4000, running > 0);

  const known = (id: string) => done.some((j) => j.id === id);
  const rawA = params.get("a") ?? "";
  const rawB = params.get("b");
  const wanted = rawB?.split(",").filter(Boolean) ?? [];
  const a = known(rawA) ? rawA : "";
  // Without references in the link, start from the last ones the user picked.
  const remembered = rawB === null && done.length > 0 ? usable(readStored(LAST_REFS, isIds, []), a).join(",") : "";
  const refs = remembered ? remembered.split(",") : usable(wanted, a);
  const stale = (rawA !== "" && !a) || wanted.some((id) => !known(id));

  function usable(ids: string[], own: string): string[] {
    return [...new Set(ids)].filter((id) => id !== own && known(id)).slice(0, MAX_REFERENCES);
  }
  const go = (nextA: string, nextRefs: string[]) => {
    const q = new URLSearchParams();
    if (nextA) q.set("a", nextA);
    if (nextRefs.length) q.set("b", nextRefs.join(","));
    setParams(q, { replace: true });
  };
  const pickRefs = (next: string[], own = a) => {
    writeStored(LAST_REFS, next);
    go(own, next);
  };

  const goRef = useRef(go);
  goRef.current = go;
  useEffect(() => {
    if (remembered) goRef.current(a, remembered.split(","));
  }, [remembered, a]);

  return (
    <div className="page compare">
      <h1 className="page-title">{t("cmp.title")}</h1>
      <p className="muted compare__lead">{t("cmp.lead")}</p>

      {jobs.error && !all ? (
        <ErrorState error={jobs.error} onRetry={jobs.reload} />
      ) : !all ? (
        <div className="track-skeleton compare__skeleton" role="status" aria-label={t("cmp.loadingTracks")} />
      ) : done.length < 2 ? (
        <div className="panel qa-empty">
          <h2 className="panel__title">{t("cmp.needTwo")}</h2>
          <p>{done.length === 1 ? t("cmp.haveOne", { name: trackTitle(done[0].filename) }) : t("cmp.uploadBoth")}</p>
          {running > 0 && <p className="muted">{t("cmp.running", { n: running })}</p>}
          <Link to="/" className="btn btn--primary">
            <Icon name="upload" size={16} /> {t("cmp.upload")}
          </Link>
        </div>
      ) : (
        <>
          <div className="picker">
            <Picker label={t("cmp.yourTrack")} value={a} jobs={done} others={refs} onPick={(id) => go(id, refs)} />
            <button
              type="button"
              className="btn btn--icon picker__swap"
              onClick={() => pickRefs(a ? [a] : [], refs[0] ?? "")}
              disabled={refs.length > 1 || (!a && !refs.length)}
              aria-label={t("cmp.swapLabel")}
              title={refs.length > 1 ? t("cmp.swapOnlyOne") : t("cmp.swap")}
            >
              <Icon name="swap" size={18} />
            </button>
            <RefPicker jobs={done} refs={refs} own={a} onChange={(next) => pickRefs(next)} />
          </div>
          {stale && (
            <p className="notice notice--info" role="status">
              {t("cmp.stale")}
            </p>
          )}
          {a && refs.length ? (
            <CompareLoader a={a} refs={refs} />
          ) : (
            <p className="compare__hint muted">{a ? t("cmp.pickRefs") : refs.length ? t("cmp.pickYours") : t("cmp.pickBoth")}</p>
          )}
        </>
      )}
    </div>
  );
}

function Picker({ label, value, others, jobs, onPick }: { label: string; value: string; others: string[]; jobs: JobSummary[]; onPick: (id: string) => void }) {
  const id = useId();
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      <select id={id} value={value} onChange={(e) => onPick(e.target.value)}>
        <option value="" disabled>
          {t("cmp.pickTrack")}
        </option>
        {jobs.map((j) => (
          <option key={j.id} value={j.id} disabled={others.includes(j.id)}>
            {trackTitle(j.filename)}
            {j.bpm != null ? ` (${bpm(j.bpm)})` : ""}
          </option>
        ))}
      </select>
    </div>
  );
}

function CompareLoader({ a, refs }: { a: string; refs: string[] }) {
  // Advice and labels are written by the server in the language asked for.
  const { lang } = useT();
  const cmp = useAsync(() => api.compare(a, refs), `${a}|${refs.join(",")}|${lang}`);
  if (cmp.error) {
    return isMissingEndpoint(cmp.error) ? (
      <div className="panel">
        <h2 className="panel__title">{t("cmp.unsupported")}</h2>
        <p className="muted">{t("cmp.unsupportedHelp")}</p>
      </div>
    ) : (
      <>
        <ErrorState error={cmp.error} onRetry={cmp.reload} />
        {refs.length > 1 && <p className="muted">{t("cmp.oneRefOnly")}</p>}
      </>
    );
  }
  if (!cmp.data) return <div className="track-skeleton compare__skeleton" role="status" aria-label={t("cmp.comparing")} />;
  // While the selection changes, the previous comparison stays on screen, dimmed.
  return (
    <div className={cmp.loading ? "compare__result compare__result--stale" : "compare__result"} aria-busy={cmp.loading} inert={cmp.loading}>
      <CompareView cmp={cmp.data} />
    </div>
  );
}

function CompareView({ cmp }: { cmp: Comparison }) {
  const page = useRef<HTMLDivElement>(null);
  const sticky = useRef<HTMLDivElement>(null);
  useStickyHeight(sticky, page);
  const { player, snap } = useAbPlayer(cmp);
  const shared = useMemo(() => sharedSections(cmp.a.sections, cmp.b.sections), [cmp]);
  const rowKeys = useMemo(() => new Set(cmp.rows.map((r) => r.key)), [cmp.rows]);

  const jump = (key: string) => {
    const el = document.getElementById(rowId(key));
    if (!el) return;
    el.scrollIntoView({ behavior: scrollBehavior(), block: "center" });
    el.focus({ preventScroll: true });
  };

  return (
    <div className="compare__body" ref={page}>
      {cmp.profile && <ProfileNote cmp={cmp} />}
      <Panel as="h2" title={t("cmp.firstChanges")}>
        {cmp.priorities.length ? (
          <ol className="priorities">
            {cmp.priorities.map((p, i) => (
              <li key={`${p.row}-${i}`}>
                <span>{inlineMarkdown(p.text)}</span>
                {rowKeys.has(p.row) && (
                  <button type="button" className="linkbtn" onClick={() => jump(p.row)}>
                    {t("cmp.seeMeasure")}
                    <span className="visually-hidden">{t("cmp.ofPriority", { n: i + 1 })}</span>
                  </button>
                )}
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("cmp.nothingUrgent", { target: cmp.profile ? t("cmp.yourRefs") : t("cmp.theRef") })}</p>
        )}
      </Panel>

      <div className="compare__sticky" ref={sticky}>
        <AbDeck cmp={cmp} player={player} snap={snap} shared={shared} />
      </div>

      <Panel as="h2" title={t("cmp.arrangement")} lead={cmp.profile ? t("cmp.noMedianArrangement", { name: trackTitle(cmp.b.filename) }) : undefined}>
        <ArrangementOverlay cmp={cmp} player={player} />
      </Panel>
      <Panel as="h2" title={t("cmp.spectrum")} lead={t("cmp.spectrumLead")}>
        <SpectrumCompare spectrum={cmp.spectrum} profile={cmp.profile} />
      </Panel>
      <Panel as="h2" title={t("cmp.rows")} lead={cmp.profile ? t("cmp.rowsLeadProfile") : undefined}>
        <RowsTable rows={cmp.rows} profile={cmp.profile} />
      </Panel>
    </div>
  );
}

/** What "the reference" means with several of them. */
function ProfileNote({ cmp }: { cmp: Comparison }) {
  const n = cmp.references.length;
  return (
    <p className="profile-note">
      <span>
        {tn("cmp.profile", { b: <strong>{t("cmp.profileB", { n })}</strong> })} {n > 2 ? t("cmp.profileRange") : t("cmp.profileFew")}
      </span>
      <span>
        {tn("cmp.profilePlays", { name: <strong>{t("cmp.quoted", { name: trackTitle(cmp.b.filename) })}</strong> })}
      </span>
    </p>
  );
}
