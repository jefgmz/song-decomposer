import { Link } from "react-router-dom";
import type { JobSummary } from "../../api/types";
import type { Preview } from "../../audio/usePreview";
import { bpm, keyName, lufs, pct, splitTitle, time, trackTitle } from "../../lib/format";
import { t } from "../../i18n";
import { Icon } from "../common/Icon";
import { Menu } from "../common/Menu";
import type { MenuItem } from "../common/Menu";
import { ProgressBar } from "../common/ProgressBar";
import { SongShape } from "../shape/SongShape";

interface Props {
  job: JobSummary;
  preview: Preview;
  onDelete: (job: JobSummary) => void;
  onRetry: (job: JobSummary) => void;
  onCompare: (job: JobSummary) => void;
}

export function JobRow({ job, preview, onDelete, onRetry, onCompare }: Props) {
  const { name, version } = splitTitle(job.filename);
  const done = job.status === "done";
  const full = trackTitle(job.filename);
  const loaded = preview.id === job.id;
  const playing = loaded && preview.playing;

  const actions: MenuItem[] = [];
  if (done) actions.push({ label: t("job.compare"), icon: <Icon name="compare" size={17} />, onSelect: () => onCompare(job) });
  if (done || job.status === "error") actions.push({ label: t("library.reanalyze"), icon: <Icon name="retry" size={17} />, onSelect: () => onRetry(job) });
  actions.push({ label: t("library.delete"), icon: <Icon name="trash" size={17} />, danger: true, onSelect: () => onDelete(job) });

  return (
    <li className={`song song--${job.status}`}>
      {done ? (
        <button
          type="button"
          className={playing ? "song__play song__play--on" : "song__play"}
          onClick={() => preview.toggle(job.id)}
          aria-label={playing ? t("job.pause", { name: full }) : t("job.play", { name: full })}
        >
          <Icon name={playing ? "pause" : "play"} size={18} />
        </button>
      ) : (
        <span className="song__play song__play--off" aria-hidden="true">
          <Icon name={job.status === "error" ? "alert" : "wave"} size={18} />
        </span>
      )}

      <div className="song__id">
        {done ? (
          <Link to={`/tema/${job.id}`} className="song__name" title={full}>
            {name}
          </Link>
        ) : (
          <span className="song__name" title={full}>
            {name}
          </span>
        )}
        <span className="song__sub">
          {version && <span className="song__version">{version}</span>}
          {job.duration_s ? <span className="readout">{time(job.duration_s)}</span> : null}
        </span>
        {done && job.error && <span className="song__warn">{t("job.reanalyzeFailed")}</span>}
        {preview.failed === job.id && <span className="song__warn">{t("job.playFailed")}</span>}
      </div>

      {done ? (
        <>
          <div className="song__shape">
            {job.shape ? (
              <>
                <SongShape shape={job.shape} />
                {/* Pointer only: the play button is the keyboard way, and the track page has a real slider. */}
                <div
                  className="song__seek"
                  onClick={(e) => {
                    const r = e.currentTarget.getBoundingClientRect();
                    preview.playFrom(job.id, (e.clientX - r.left) / r.width);
                  }}
                  title={t("job.listenFrom")}
                  aria-hidden="true"
                />
                {loaded && <span className="song__head" style={{ left: `${preview.position * 100}%` }} aria-hidden="true" />}
              </>
            ) : (
              <span className="faint">{t("job.noShape")}</span>
            )}
          </div>
          <dl className="song__facts">
            <Fact label={t("job.tempo")}>{job.bpm != null ? bpm(job.bpm) : "–"}</Fact>
            <Fact label={t("job.key")}>
              {job.key ? keyName(job.key) : "–"} {job.camelot && <span className="song__camelot">{job.camelot}</span>}
            </Fact>
            <Fact label={t("job.loudness")}>{job.lufs != null ? lufs(job.lufs) : "–"}</Fact>
          </dl>
        </>
      ) : job.status === "error" ? (
        <div className="song__state">
          <p className="song__error" role="status">
            {job.error ?? t("job.error")}
          </p>
          <button type="button" className="btn btn--sm" onClick={() => onRetry(job)}>
            {t("common.retry")}
          </button>
        </div>
      ) : (
        <div className="song__state song__state--busy">
          <span className="song__stage">
            <span>{job.stage ?? (job.status === "queued" ? t("job.waiting") : t("job.analyzing"))}</span>
            <span className="readout">{pct(job.progress)}</span>
          </span>
          <ProgressBar value={job.progress} label={t("job.progressOf", { name: full })} />
        </div>
      )}

      <Menu label={t("job.more", { name: full })} items={actions} />
    </li>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="visually-hidden">{label}</dt>
      <dd title={label}>{children}</dd>
    </div>
  );
}
