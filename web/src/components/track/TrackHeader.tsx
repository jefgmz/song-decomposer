import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Job, SongReport } from "../../api/types";
import type { TrackPlayer } from "../../audio/useTrackPlayer";
import { keyName, lufs, num, pctValue, splitTitle, time, trackTitle } from "../../lib/format";
import { FEEL_NAME } from "../../lib/vocab";
import { t, t as tr, tn } from "../../i18n";
import { MeasuredValue, Sure } from "../common/Confidence";
import { Icon } from "../common/Icon";
import { PlayButton } from "../player/PlayerBar";
import { Review } from "../qa/Review";
import { BundleButton } from "./BundleButton";

export function BackLink() {
  return (
    <Link to="/" className="back-link">
      <Icon name="back" size={16} /> {t("track.back")}
    </Link>
  );
}

export function TrackHeader({ job, report, track }: { job: Job; report: SongReport; track: TrackPlayer }) {
  const { tempo, key, loudness, patterns, groove } = report;
  const { name, version } = splitTitle(job.filename);
  const s16 = groove?.swing_16;
  const s8 = groove?.swing_8;
  // The sixteenths are the swing a DAW sets; the eighths only speak when those cannot.
  const swing =
    s16 && (!s8 || s16.confidence >= Math.min(0.6, s8.confidence)) ? { sixteenths: true, m: s16 } : s8 ? { sixteenths: false, m: s8 } : null;

  return (
    <header className="track-head">
      <BackLink />
      <div className="track-head__top">
        <PlayButton track={track} className="track-head__play" />
        <div className="track-head__id">
          <h1 className="track-head__title" title={trackTitle(job.filename)}>
            {name}
          </h1>
          <p className="track-head__sub">
            {version && <span>{version}</span>}
            <span className="readout">{time(report.source.duration_s)}</span>
          </p>
        </div>
        <div className="track-head__actions">
          <Link to={`/comparar?a=${job.id}`} className="btn">
            <Icon name="compare" size={17} /> {t("track.compare")}
          </Link>
          <BundleButton jobId={job.id} filename={job.filename} />
        </div>
      </div>

      <dl className="facts">
        <Fact
          label={t("track.tempo")}
          sure={tempo?.bpm.confidence}
          detail={tempo ? `${tempo.time_signature}, ${tempo.click_locked.value ? t("track.steady") : t("track.breathing")}${tempoNote(tempo)}` : null}
        >
          {tempo && (
            <>
              <MeasuredValue m={tempo.bpm}>{num(tempo.bpm.value, 1, { trim: true })} BPM</MeasuredValue>
              <Review claim="tempo.bpm" />
            </>
          )}
        </Fact>
        <Fact label={t("track.key")} sure={key?.key.confidence} detail={key?.alternatives.length ? t("track.keyAlternatives", { keys: key.alternatives.map(keyName).join(", ") }) : null} title={key?.key.note ?? undefined}>
          {key && (
            <>
              <MeasuredValue m={key.key}>
                {keyName(key.key.value)} <span className="facts__aside">{key.camelot}</span>
              </MeasuredValue>
              <Review claim="key" />
            </>
          )}
        </Fact>
        <Fact
          label={t("track.loudness")}
          sure={loudness ? 1 : undefined}
          detail={loudness ? t("track.loudnessDetail", { peak: num(loudness.true_peak_dbtp, 1, { signed: true }), lra: num(loudness.lra_lu, 1) }) : null}
        >
          {loudness && lufs(loudness.integrated_lufs.value)}
        </Fact>
        <Fact label={t("track.groove")} sure={groove?.feel.confidence} detail={swing ? <SwingDetail swing={swing} /> : null}>
          {groove && (
            <>
              <MeasuredValue m={groove.feel}>{FEEL_NAME[groove.feel.value] ?? groove.feel.value}</MeasuredValue>
              <Review claim="groove.feel" />
            </>
          )}
        </Fact>
        <Fact
          label={t("track.pattern")}
          sure={patterns?.best?.confidence}
          detail={
            patterns && (
              <>
                {patterns.best && patterns.description}
                {patterns.best && <Review claim="patterns.best" />}
              </>
            )
          }
          wide
        >
          {patterns?.best ? (
            <MeasuredValue m={patterns.best} hedgeMedium>
              {patterns.matches[0]?.label ?? patterns.best.note ?? patterns.best.value}
            </MeasuredValue>
          ) : patterns ? (
            // No known name fits: what the drums play says more than the closest one would.
            <span className="facts__plain">{patterns.description || t("track.noPattern")}</span>
          ) : null}
        </Fact>
      </dl>
    </header>
  );
}

/** Half and double time are the same music: say the other count when a person could well use it. */
function tempoNote(t: { bpm: { confidence: number }; alternatives_bpm: number[] }): string {
  const other = t.alternatives_bpm.filter((b) => b >= 60 && b <= 200);
  return t.bpm.confidence < 0.9 && other.length ? tr("track.alsoCount", { bpm: other.map((b) => num(b, 0)).join(tr("common.or")) }) : "";
}

function SwingDetail({ swing }: { swing: { sixteenths: boolean; m: { value: number; confidence: number } } }) {
  return (
    <>
      {tn("track.swingAt", {
        label: swing.sixteenths ? t("track.swing16") : t("track.swing8"),
        value: <MeasuredValue m={swing.m}>{pctValue(swing.m.value, 0)}</MeasuredValue>,
      })}
      {swing.sixteenths && <Review claim="groove.swing_16" />}
    </>
  );
}

interface FactProps {
  label: string;
  detail: ReactNode;
  /** Confidence of the value: said in figures, next to its name. */
  sure?: number;
  title?: string;
  wide?: boolean;
  children: ReactNode;
}

function Fact({ label, detail, sure, title, wide, children }: FactProps) {
  return (
    <div className={wide ? "facts__item facts__item--wide" : "facts__item"} title={title}>
      <dt>
        {label}
        {sure !== undefined && <Sure c={sure} />}
      </dt>
      <dd className="facts__value">{children || <span className="faint">{t("common.noData")}</span>}</dd>
      {detail && <dd className="facts__detail">{detail}</dd>}
    </div>
  );
}
