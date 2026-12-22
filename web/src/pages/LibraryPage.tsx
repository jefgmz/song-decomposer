import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { Job, JobSummary, SongShape as Shape } from "../api/types";
import { STEMS } from "../api/types";
import { usePreview } from "../audio/usePreview";
import { ConfirmDialog } from "../components/common/ConfirmDialog";
import { ErrorState, describeError } from "../components/common/ErrorState";
import { DropOverlay, UploadButton, isAudioFile, useWindowDrop } from "../components/library/Upload";
import { JobRow } from "../components/library/JobRow";
import { SongShape } from "../components/shape/SongShape";
import { useInterval } from "../hooks/useAsync";
import { Icon } from "../components/common/Icon";
import type { MsgKey } from "../i18n";
import { locale, t, useT } from "../i18n";
import { keyName, trackTitle } from "../lib/format";
import { readStored, writeStored } from "../lib/storage";
import { STEM_COLOR, STEM_NAME } from "../lib/vocab";

type Pending = { kind: "delete" | "reanalyze"; job: JobSummary } | null;
type Notice = { tone: "info" | "error"; text: string } | null;

const isActive = (j: Job) => j.status === "queued" || j.status === "running";

const EMPTY_SUMMARY = { bpm: null, key: null, camelot: null, pattern: null, lufs: null, shape: null };

export function LibraryPage() {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [pending, setPending] = useState<Pending>(null);
  const { lang } = useT();

  const refresh = useCallback(async () => {
    try {
      const list = await api.listJobs();
      setJobs(list);
      setLoadError(null);
    } catch (e) {
      setLoadError(e);
    }
  }, []);

  useEffect(() => {
    document.title = t("library.docTitle");
    void refresh();
  }, [refresh, lang]);

  // Poll each running job every ~1 s; when one finishes, reload the list for its BPM / key / LUFS.
  const anyActive = useMemo(() => (jobs ?? []).some(isActive), [jobs]);
  useInterval(
    async () => {
      if (!jobs) return;
      const active = jobs.filter(isActive);
      const fresh = await Promise.all(active.map((j) => api.getJob(j.id).catch(() => null)));
      let finished = false;
      setJobs((prev) =>
        (prev ?? []).map((j) => {
          const f = fresh.find((x) => x?.id === j.id);
          if (!f) return j;
          if (!isActive(f)) finished = true;
          return { ...j, ...f };
        }),
      );
      if (finished) await refresh();
    },
    1000,
    anyActive,
  );

  // While the backend is down, try again every few seconds.
  useInterval(refresh, 4000, loadError !== null);

  const upload = async (files: File[]) => {
    const audio = files.filter(isAudioFile);
    const rejected = files.filter((f) => !isAudioFile(f));
    if (!audio.length) {
      setNotice({ tone: "error", text: t("library.notAudio", { name: rejected[0]?.name ?? "" }) });
      return;
    }
    setUploading(true);
    setNotice(rejected.length ? { tone: "error", text: t("library.skipped", { n: rejected.length }) } : null);
    const known = new Set((jobs ?? []).map((j) => j.id));
    try {
      for (const f of audio) {
        const job = await api.createJob(f);
        if (known.has(job.id)) {
          setNotice({ tone: "info", text: t("library.duplicate", { name: trackTitle(f.name) }) });
        }
        setJobs((prev) => [{ ...EMPTY_SUMMARY, ...job }, ...(prev ?? []).filter((j) => j.id !== job.id)]);
      }
    } catch (e) {
      const { title, detail } = describeError(e);
      setNotice({ tone: "error", text: `${title}. ${detail}` });
    } finally {
      setUploading(false);
    }
  };

  const confirm = async () => {
    if (!pending) return;
    const { kind, job } = pending;
    setPending(null);
    try {
      if (kind === "delete") {
        await api.deleteJob(job.id);
        setJobs((prev) => (prev ?? []).filter((j) => j.id !== job.id));
      } else {
        await retry(job);
      }
    } catch (e) {
      setNotice({ tone: "error", text: describeError(e).detail });
    }
  };

  const retry = async (job: JobSummary) => {
    try {
      const fresh = await api.retryJob(job.id);
      setJobs((prev) => (prev ?? []).map((j) => (j.id === job.id ? { ...j, ...EMPTY_SUMMARY, ...fresh } : j)));
    } catch (e) {
      setNotice({ tone: "error", text: describeError(e).detail });
    }
  };

  const over = useWindowDrop((f) => void upload(f));
  const preview = usePreview();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>(() => readStored("sd.library.sort", isSort, "recent"));
  const shown = useMemo(() => arrange(jobs ?? [], query, sort), [jobs, query, sort]);
  const empty = jobs !== null && jobs.length === 0;
  const many = (jobs?.length ?? 0) > 3;

  return (
    <div className="page library">
      {over && <DropOverlay />}
      {!empty && (
        <div className="library__head">
          <h1 className="page-title library__title">{t("library.title")}</h1>
          {many && (
            <div className="library__tools">
              <label className="search">
                <Icon name="search" size={17} />
                <span className="visually-hidden">{t("library.searchLabel")}</span>
                <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("library.searchPlaceholder")} />
              </label>
              <label className="sorter">
                <span className="visually-hidden">{t("library.sortLabel")}</span>
                <select
                  value={sort}
                  onChange={(e) => {
                    setSort(e.target.value as Sort);
                    writeStored("sd.library.sort", e.target.value);
                  }}
                >
                  {Object.entries(SORTS).map(([k, label]) => (
                    <option key={k} value={k}>
                      {t(label)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          <UploadButton onFiles={(f) => void upload(f)} busy={uploading}>
            {t("library.analyze")}
          </UploadButton>
        </div>
      )}

      {notice && (
        <div className={`notice notice--${notice.tone}`} role={notice.tone === "error" ? "alert" : "status"}>
          <span>{notice.text}</span>
          <button type="button" className="btn btn--ghost btn--sm" onClick={() => setNotice(null)}>
            {t("common.close")}
          </button>
        </div>
      )}

      {loadError !== null && jobs === null ? (
        <ErrorState error={loadError} onRetry={() => void refresh()} />
      ) : empty ? (
        <Welcome>
          <UploadButton onFiles={(f) => void upload(f)} busy={uploading}>
            {t("library.choose")}
          </UploadButton>
        </Welcome>
      ) : jobs === null ? (
        <ul className="songs songs--loading" aria-busy="true" aria-label={t("library.loading")}>
          {[0, 1, 2].map((i) => (
            <li key={i} className="song song--skeleton" />
          ))}
        </ul>
      ) : (
        <>
          {loadError !== null && (
            <p className="notice notice--error" role="alert">
              {t("library.stale", { title: describeError(loadError).title })}
            </p>
          )}
          <ul className="songs">
            {shown.map((j) => (
              <JobRow
                key={j.id}
                job={j}
                preview={preview}
                onCompare={(job) => navigate(`/comparar?a=${job.id}`)}
                onDelete={(job) => setPending({ kind: "delete", job })}
                onRetry={(job) => (job.status === "done" ? setPending({ kind: "reanalyze", job }) : void retry(job))}
              />
            ))}
          </ul>
          {!shown.length && (
            <p className="library__none muted">
              {t("library.noMatch", { query })}{" "}
              <button type="button" className="linkbtn" onClick={() => setQuery("")}>
                {t("library.showAll")}
              </button>
            </p>
          )}
          {shown.some((j) => j.shape) && <StemLegend />}
        </>
      )}

      <ConfirmDialog
        open={pending !== null}
        title={pending?.kind === "delete" ? t("library.deleteTitle") : t("library.reanalyzeTitle")}
        body={
          pending?.kind === "delete"
            ? t("library.deleteBody", { name: trackTitle(pending.job.filename) })
            : t("library.reanalyzeBody", { name: pending ? trackTitle(pending.job.filename) : "" })
        }
        confirmLabel={pending?.kind === "delete" ? t("library.delete") : t("library.reanalyze")}
        danger={pending?.kind === "delete"}
        onConfirm={() => void confirm()}
        onCancel={() => setPending(null)}
      />
    </div>
  );
}

const SORTS = {
  recent: "library.sort.recent",
  name: "library.sort.name",
  bpm: "library.sort.bpm",
  key: "library.sort.key",
} satisfies Record<string, MsgKey>;
type Sort = keyof typeof SORTS;
const isSort = (v: unknown): v is Sort => typeof v === "string" && v in SORTS;

const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Search by name, key ("1A", "G♯ minor") or tempo, then sort. */
function arrange(jobs: JobSummary[], query: string, sort: Sort): JobSummary[] {
  const words = plain(query).split(/\s+/).filter(Boolean);
  const text = (j: JobSummary) =>
    plain([trackTitle(j.filename), j.camelot, j.key && keyName(j.key), j.key, j.bpm && Math.round(j.bpm)].filter(Boolean).join(" "));
  const found = words.length ? jobs.filter((j) => words.every((w) => text(j).includes(w))) : [...jobs];
  // Unknown values go last. "recent" is the order the backend sends.
  const camelot = (j: JobSummary) => (j.camelot ? parseInt(j.camelot) * 2 + (j.camelot.endsWith("B") ? 1 : 0) : 99);
  if (sort === "name") found.sort((a, b) => trackTitle(a.filename).localeCompare(trackTitle(b.filename), locale()));
  if (sort === "bpm") found.sort((a, b) => (a.bpm ?? 999) - (b.bpm ?? 999));
  if (sort === "key") found.sort((a, b) => camelot(a) - camelot(b));
  return found;
}

function StemLegend() {
  return (
    <ul className="legend library__legend" aria-label={t("library.legend")}>
      {STEMS.map((s) => (
        <li key={s}>
          <span className="legend__sw" style={{ background: STEM_COLOR[s] }} />
          {STEM_NAME[s]}
        </li>
      ))}
    </ul>
  );
}

/** The first visit: what the app does, shown with the shape a song will have. */
function Welcome({ children }: { children: ReactNode }) {
  return (
    <section className="welcome">
      <SongShape shape={SAMPLE} className="welcome__shape" />
      <h1 className="welcome__title">{t("welcome.title")}</h1>
      <p className="welcome__text">{t("welcome.text")}</p>
      {children}
      <p className="muted welcome__note">{t("welcome.note")}</p>
    </section>
  );
}

/** A made-up tech house arrangement: drums, bass in, break with vocals, drop, drums out. */
const SAMPLE: Shape = (() => {
  const out: Shape = { drums: [], bass: [], vocals: [], other: [] };
  for (let i = 0; i < 96; i++) {
    const ripple = 1 + 0.07 * Math.sin(i * 2.4);
    const pause = i > 47 && i < 62;
    out.drums.push(pause ? 0 : (i < 88 ? 52 : 52 - (i - 88) * 5) * ripple);
    out.bass.push(i > 13 && i < 80 && !pause ? 30 * ripple : pause ? Math.max(0, 40 - (i - 48) * 4) : 0);
    out.vocals.push((i > 30 && i < 47 && i % 8 < 4) || (pause && i > 52) ? 14 + (pause ? (i - 52) * 3 : 0) : 0);
    out.other.push(i > 24 && i < 88 ? (pause ? 26 : 12) * ripple : 0);
  }
  return out;
})();
