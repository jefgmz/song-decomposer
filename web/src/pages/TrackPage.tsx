import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import type { Job, Peaks, SongReport } from "../api/types";
import { ArrangementPanel } from "../components/analysis/ArrangementPanel";
import { BassPanel } from "../components/analysis/BassPanel";
import { DownloadsPanel } from "../components/analysis/DownloadsPanel";
import { GroovePanel } from "../components/analysis/GroovePanel";
import { RecipePanel } from "../components/analysis/RecipePanel";
import { RolesPanel } from "../components/analysis/RolesPanel";
import { SoundPanel } from "../components/analysis/SoundPanel";
import { ErrorState } from "../components/common/ErrorState";
import { Icon } from "../components/common/Icon";
import { ProgressBar } from "../components/common/ProgressBar";
import { MixerStore, effectiveGain } from "../audio/mixer";
import { useTrackPlayer } from "../audio/useTrackPlayer";
import { PlayerBar } from "../components/player/PlayerBar";
import { Timeline } from "../components/player/Timeline";
import { QaPanel, ReviewToggle } from "../components/qa/QaPanel";
import { QaContext, useAnnotations } from "../qa/context";
import type { QaView } from "../qa/context";
import { RollPanel } from "../components/roll/RollPanel";
import type { RollKind } from "../lib/notes";
import { SummaryTab } from "../components/track/SummaryTab";
import { BackLink, TrackHeader } from "../components/track/TrackHeader";
import { useAsync, useInterval } from "../hooks/useAsync";
import { useStickyHeight } from "../hooks/useStickyHeight";
import { scrollBehavior } from "../lib/dom";
import { pct, trackTitle } from "../lib/format";
import { barStarts as computeBarStarts } from "../lib/timeline";
import { readStored, writeStored } from "../lib/storage";
import { t, useT } from "../i18n";

// The ids are part of the address (/tema/<id>/<tab>) and stay the same in every language.
const TABS = [
  { id: "resumen", label: "tab.resumen" },
  { id: "arreglo", label: "tab.arreglo" },
  { id: "groove", label: "tab.groove" },
  { id: "mezcla", label: "tab.mezcla" },
  { id: "bajo", label: "tab.bajo" },
  { id: "recrear", label: "tab.recrear" },
  { id: "descargas", label: "tab.descargas" },
  { id: "revision", label: "tab.revision" },
] as const;
type TabId = (typeof TABS)[number]["id"];

/** Remounts per id so no state (player, scroll spy, job) leaks from one track to the next. */
export function TrackPage() {
  const { id = "" } = useParams();
  return <TrackPageFor key={id} id={id} />;
}

function TrackPageFor({ id }: { id: string }) {
  // The job's stage and errors are written by the server: ask again in the new language.
  const { lang } = useT();
  const jobState = useAsync(() => api.getJob(id), `${id}|${lang}`);
  const [job, setJob] = useState<Job | null>(null);
  /** Times the track turned out to be re-analyzed under this page: each one remounts report and reviews. */
  const [conflicts, setConflicts] = useState(0);
  useEffect(() => setJob(jobState.data ?? null), [jobState.data]);

  const active = job?.status === "queued" || job?.status === "running";
  useInterval(
    async () => {
      const j = await api.getJob(id);
      setJob(j);
    },
    1000,
    active,
  );

  useEffect(() => {
    document.title = job ? `${trackTitle(job.filename)} · Song Decomposer` : "Song Decomposer";
  }, [job]);

  if (jobState.error && !job) {
    return (
      <div className="page page--narrow">
        <BackLink />
        <ErrorState error={jobState.error} onRetry={jobState.reload} />
      </div>
    );
  }
  if (!job) return <div className="page page--narrow"><p className="muted" aria-busy="true">{t("common.loading")}</p></div>;

  if (job.status !== "done") return <JobInProgress job={job} onRetried={setJob} />;
  return (
    <TrackDone
      key={conflicts}
      job={job}
      reloaded={conflicts > 0}
      onConflict={() => {
        setConflicts((n) => n + 1);
        jobState.reload();
      }}
    />
  );
}

function JobInProgress({ job, onRetried }: { job: Job; onRetried: (j: Job) => void }) {
  const [retryError, setRetryError] = useState<unknown>(null);
  const retry = async () => {
    try {
      onRetried(await api.retryJob(job.id));
      setRetryError(null);
    } catch (e) {
      setRetryError(e);
    }
  };
  return (
    <div className="page page--narrow">
      <BackLink />
      <div className="panel inprogress">
        <div className="inprogress__head">
          <h1 className="inprogress__title">{trackTitle(job.filename)}</h1>
        </div>
        {job.status === "error" ? (
          <>
            <p className="inprogress__error">
              {job.stage && <strong>{t("track.failedAt", { stage: job.stage })}</strong>}
              {job.error ?? t("job.error")}
            </p>
            <p className="muted">{t("track.failedHelp")}</p>
            <button type="button" className="btn btn--primary" onClick={() => void retry()}>
              <Icon name="retry" size={16} /> {t("common.retry")}
            </button>
            {retryError !== null && <ErrorState error={retryError} />}
          </>
        ) : (
          <>
            <div className="job__stage">
              <span>{job.stage ?? t("track.queued")}</span>
              <span className="readout">{pct(job.progress)}</span>
            </div>
            <ProgressBar value={job.progress} label={t("track.progress")} />
            <p className="muted">
              {t("track.progressHelp")}
            </p>
          </>
        )}
      </div>
    </div>
  );
}

interface TrackDoneProps {
  job: Job;
  /** The page was reloaded because the track was re-analyzed meanwhile. */
  reloaded: boolean;
  onConflict: () => void;
}

function TrackDone({ job, reloaded, onConflict }: TrackDoneProps) {
  // The report is written in the language asked for; the old one stays on screen until the new one arrives.
  const { lang } = useT();
  const report = useAsync(() => api.getReport(job.id), `${job.id}${job.finished_at}|${lang}`);
  const peaks = useAsync(() => api.getPeaks(job.id).catch(() => null), job.id + job.finished_at);

  if (report.error)
    return (
      <div className="page page--narrow">
        <BackLink />
        <ErrorState error={report.error} onRetry={report.reload} />
      </div>
    );
  if (!report.data || peaks.loading)
    return (
      <div className="page">
        <div className="track-skeleton" aria-busy="true" aria-label={t("track.loadingAnalysis")} />
      </div>
    );
  return <TrackView job={job} report={report.data} peaks={peaks.data ?? null} reloaded={reloaded} onConflict={onConflict} />;
}

const isString = (v: unknown): v is string => typeof v === "string";

/** Notices about the analysis itself: reloaded under the user, or kept after a failed re-analysis. */
function JobNotices({ job, reloaded }: { job: Job; reloaded: boolean }) {
  const [showReloaded, setShowReloaded] = useState(reloaded);
  const key = `sd.warning.${job.id}`;
  const warning = job.error ? `${job.finished_at ?? ""}|${job.error}` : "";
  const [dismissed, setDismissed] = useState(() => readStored(key, isString, ""));
  return (
    <>
      {showReloaded && (
        <div className="notice notice--info" role="status">
          <span>{t("track.reloaded")}</span>
          <button type="button" className="btn btn--ghost btn--sm" onClick={() => setShowReloaded(false)}>
            {t("common.close")}
          </button>
        </div>
      )}
      {warning && dismissed !== warning && (
        <div className="notice notice--warn" role="status">
          <span>{job.error}</span>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={() => {
              setDismissed(warning);
              writeStored(key, warning);
            }}
          >
            {t("common.close")}
          </button>
        </div>
      )}
    </>
  );
}

function TrackView({ job, report, peaks, reloaded, onConflict }: TrackDoneProps & { report: SongReport; peaks: Peaks | null }) {
  const track = useTrackPlayer(job.id, report, peaks);
  const { player, snap, sources, duration } = track;
  const [mixer] = useState(() => new MixerStore());
  const channels = useSyncExternalStore(mixer.subscribe, mixer.get);
  const notes = useAsync(() => api.getNotes(job.id), job.id + job.finished_at);
  const starts = useMemo(() => computeBarStarts(report, duration), [report, duration]);
  const roll = (kind: RollKind) => <RollPanel kind={kind} state={notes} report={report} track={track} mixer={mixer} />;
  const listen = (t: number) => {
    player.seek(t);
    void player.play();
  };

  // One mixer strip per stem that can sound, or the mix.
  const strips = sources.length ? sources.map((s) => s.id).join(",") : "mix";
  useEffect(() => mixer.reset(strips.split(",")), [mixer, strips]);
  useEffect(() => {
    channels.forEach((c) => player.setGain(c.id, effectiveGain(c, channels)));
  }, [player, channels]);

  const { tab, open } = useTab(job.id);
  const review = useReviewMode(tab, open);
  const annotations = useAnnotations(job.id, report, listen, onConflict);
  const qa = useMemo(() => ({ ...annotations, ...review.view }), [annotations, review.view]);

  const pageRef = useRef<HTMLDivElement>(null);
  const tabsRef = useRef<HTMLDivElement>(null);
  useStickyHeight(tabsRef, pageRef);
  // What was asked for should be on screen: up to the top of the tab when the last one was scrolled past it,
  // down to it when the arrangement leaves it little room.
  const anchor = useRef<HTMLDivElement>(null);
  const show = (id: TabId) => {
    open(id);
    const top = anchor.current?.getBoundingClientRect().top ?? 0;
    if (top < 0) window.scrollBy(0, top);
    else if (top > window.innerHeight * 0.4) window.scrollBy({ top, behavior: scrollBehavior() });
  };

  const skipped = report.skipped ?? {};
  const panels: Record<TabId, ReactNode> = {
    resumen: <SummaryTab report={report} jobId={job.id} onOpen={show} />,
    arreglo: <ArrangementPanel arrangement={report.arrangement} skipped={skipped.arrangement} onSeek={(t) => player.seek(t)} onListen={listen} />,
    groove: <GroovePanel groove={report.groove} patterns={report.patterns} pocket={report.pocket} voices={report.voices} skipped={skipped} roll={roll("drums")} />,
    mezcla: (
      <>
        <RolesPanel roles={report.roles} arrangement={report.arrangement} skipped={skipped.roles} />
        <SoundPanel sound={report.sound} bpm={report.tempo?.bpm.value ?? null} skipped={skipped.sound} />
      </>
    ),
    bajo: <BassPanel bassline={report.bassline} keyReport={report.key} skipped={skipped.bassline} roll={roll("bass")} />,
    recrear: <RecipePanel jobId={job.id} />,
    descargas: <DownloadsPanel jobId={job.id} report={report} />,
    revision: <QaPanel jobId={job.id} />,
  };
  const tabs = TABS.filter((tab) => tab.id !== "revision" || review.view.reviewing);

  return (
    <QaContext.Provider value={qa}>
      <div className="page track" ref={pageRef}>
        <TrackHeader job={job} report={report} track={track} />
        <JobNotices job={job} reloaded={reloaded} />

        <section className="deck" aria-label={t("track.deck")}>
          <Timeline
            player={player}
            duration={duration}
            peaks={peaks}
            arrangement={report.arrangement}
            barStarts={starts}
            mixer={mixer}
            channels={channels}
            playable={snap.playable}
          />
        </section>

        <div ref={anchor} />
        <div className="track__sticky" ref={tabsRef}>
          <TabList tabs={tabs} current={tab} onOpen={show} />
          <ReviewToggle onToggle={review.toggle} />
        </div>

        {tabs.map((p) => (
          <div key={p.id} id={`panel-${p.id}`} role="tabpanel" aria-labelledby={`tab-${p.id}`} data-tab={p.id} className="track__panel" hidden={p.id !== tab}>
            {panels[p.id]}
          </div>
        ))}
      </div>
      <PlayerBar track={track} report={report} barStarts={starts} mixer={mixer} channels={channels} />
    </QaContext.Provider>
  );
}

/** The open tab lives in the address (/tema/<id>/<tab>), so it survives a reload and can be linked. */
function useTab(jobId: string): { tab: TabId; open: (id: TabId) => void } {
  const { tab: raw } = useParams();
  const navigate = useNavigate();
  const tab = TABS.find((x) => x.id === raw)?.id ?? "resumen";
  // Replaced, not pushed: "back" returns to the library.
  const open = useCallback((id: TabId) => navigate(id === "resumen" ? `/tema/${jobId}` : `/tema/${jobId}/${id}`, { replace: true }), [navigate, jobId]);
  return { tab, open };
}

const isBool = (v: unknown): v is boolean => typeof v === "boolean";

function useReviewMode(tab: TabId, open: (id: TabId) => void): { view: QaView; toggle: () => void } {
  const [reviewing, setReviewing] = useState(() => readStored("sd.reviewing", isBool, false) || tab === "revision");
  const [target, setTarget] = useState<{ claim: string; then: (el: HTMLElement) => void } | null>(null);

  const set = (on: boolean) => {
    setReviewing(on);
    writeStored("sd.reviewing", on);
    if (!on && tab === "revision") open("resumen");
  };
  const reveal = useCallback((claim: string, then: (el: HTMLElement) => void) => {
    setReviewing(true);
    setTarget({ claim, then });
  }, []);

  // Once its buttons exist: open the tab that has them, and only then act on them.
  useEffect(() => {
    if (!target) return;
    const el = document.querySelector<HTMLElement>(`[data-claim="${CSS.escape(target.claim)}"]`);
    const home = el?.closest<HTMLElement>("[data-tab]")?.dataset.tab as TabId | undefined;
    if (el && home && home !== tab) {
      open(home);
      return; // back here when the tab is open
    }
    if (el) target.then(el);
    setTarget(null);
  }, [target, tab, open]);

  const view = useMemo(() => ({ reviewing, reveal }), [reviewing, reveal]);
  return { view, toggle: () => set(!reviewing) };
}

function TabList({ tabs, current, onOpen }: { tabs: readonly (typeof TABS)[number][]; current: TabId; onOpen: (id: TabId) => void }) {
  const root = useRef<HTMLDivElement>(null);
  // On a phone the open tab may be out of view.
  useEffect(() => {
    const el = root.current?.querySelector<HTMLElement>("[aria-selected=true]");
    if (el && root.current) root.current.scrollLeft = el.offsetLeft - (root.current.clientWidth - el.offsetWidth) / 2;
  }, [current]);
  const onKeyDown = (e: KeyboardEvent) => {
    const i = tabs.findIndex((tab) => tab.id === current);
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    const id = tabs[(next + tabs.length) % tabs.length].id;
    onOpen(id);
    document.getElementById(`tab-${id}`)?.focus({ preventScroll: true });
  };
  return (
    <div className="tabs" role="tablist" aria-label={t("track.tabs")} ref={root} onKeyDown={onKeyDown}>
      {tabs.map((tab) => (
        <button
          key={tab.id}
          id={`tab-${tab.id}`}
          type="button"
          role="tab"
          aria-selected={tab.id === current}
          aria-controls={`panel-${tab.id}`}
          tabIndex={tab.id === current ? 0 : -1}
          className="tabs__tab"
          onClick={() => onOpen(tab.id)}
        >
          {t(tab.label)}
        </button>
      ))}
    </div>
  );
}
