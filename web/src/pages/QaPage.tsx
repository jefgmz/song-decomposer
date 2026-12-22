import { useEffect } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { QaClaimStat } from "../api/types";
import { ErrorState } from "../components/common/ErrorState";
import { ReliabilityTable } from "../components/reliability/ReliabilityTable";
import { Icon } from "../components/common/Icon";
import { useAsync } from "../hooks/useAsync";
import { CLAIM_GROUP_LABEL } from "../lib/claims";
import { pct } from "../lib/format";
import { t, tn, useT } from "../i18n";

/** What the figures are worth: measured where the answer is known, and by the producer's own ears. */
export function QaPage() {
  // Labels and explanations come from the server, in the language asked for.
  const { lang } = useT();
  const reliability = useAsync(() => api.reliability(), `reliability|${lang}`);
  const summary = useAsync(() => api.qaSummary(), `qa|${lang}`);
  useEffect(() => {
    document.title = t("qaPage.docTitle");
  }, [lang]);
  const zip = api.goldenZipUrl();

  const s = summary.data;
  const empty = s && s.reviewed === 0;
  const rows = s ? [...s.by_claim].sort(byGroupOrder) : [];
  const total = rows.reduce(
    (a, r) => ({ ok: a.ok + r.ok, wrong: a.wrong + r.wrong, unsure: a.unsure + r.unsure }),
    { ok: 0, wrong: 0, unsure: 0 },
  );
  const overall = total.ok + total.wrong ? total.ok / (total.ok + total.wrong) : null;

  return (
    <div className="page qa-page">
      <Link to="/" className="back-link">
        <Icon name="back" size={16} /> {t("track.back")}
      </Link>
      <h1 className="page-title">{t("qaPage.title")}</h1>
      <p className="muted qa-page__lead">{t("qaPage.lead")}</p>
      {reliability.data ? (
        <ReliabilityTable rows={reliability.data} />
      ) : reliability.error ? (
        <ErrorState error={reliability.error} onRetry={reliability.reload} />
      ) : (
        <div className="track-skeleton qa-page__skeleton" aria-busy="true" aria-label={t("qaPage.loadingReliability")} />
      )}

      <div className="qa-page__head">
        <div>
          <h2 className="page-title">{t("qaPage.byEar")}</h2>
          <p className="muted qa-page__lead">{t("qaPage.byEarLead")}</p>
        </div>
        <a
          className="btn btn--primary"
          href={zip ?? undefined}
          download
          aria-disabled={zip && !empty ? undefined : "true"}
          onClick={(e) => (!zip || empty) && e.preventDefault()}
          title={!zip ? t("bundle.demo") : empty ? t("qaPage.zipEmpty") : t("qaPage.zipTitle")}
        >
          <Icon name="download" size={16} /> {t("qaPage.downloadZip")}
        </a>
      </div>

      {summary.error ? (
        <ErrorState error={summary.error} onRetry={summary.reload} />
      ) : !s ? (
        <div className="track-skeleton qa-page__skeleton" aria-busy="true" aria-label={t("qaPage.loadingSummary")} />
      ) : empty ? (
        <div className="panel qa-empty">
          <h2 className="panel__title">{t("qaPage.emptyTitle")}</h2>
          <p>
            {tn("qaPage.emptyBody", {
              ok: <span className="verdict verdict--ok">✓</span>,
              wrong: <span className="verdict verdict--wrong">✗</span>,
              unsure: <span className="verdict verdict--unsure">?</span>,
            })}
          </p>
          <p className="muted">{t("qaPage.emptyMore")}</p>
          <Link to="/" className="btn">
            {t("library.choose")}
          </Link>
        </div>
      ) : (
        <>
          <dl className="qa-kpis">
            <div>
              <dt>{t("qaPage.songs")}</dt>
              <dd className="readout">{s.songs}</dd>
            </div>
            <div>
              <dt>{t("qaPage.reviewed")}</dt>
              <dd className="readout">{s.reviewed}</dd>
            </div>
            <div>
              <dt>{t("qaPage.overall")}</dt>
              <dd className="readout">{overall != null ? pct(overall) : "–"}</dd>
            </div>
          </dl>

          <div className="panel">
            <table className="table qa-table">
              <thead>
                <tr>
                  <th scope="col">{t("qaPage.colClaim")}</th>
                  <th scope="col" className="qa-table__bar">
                    {t("qaPage.colReviews")}
                  </th>
                  <th scope="col" className="num">
                    <span title={t("qaPage.colCounts")}>✓ / ✗ / ?</span>
                  </th>
                  <th scope="col" className="num">
                    {t("qaPage.colAccuracy")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <ClaimRow key={r.claim} r={r} />
                ))}
              </tbody>
            </table>
            <ul className="legend">
              <li>
                <span className="legend__sw" style={{ background: "var(--ok)" }} /> {t("qaPage.correct")}
              </li>
              <li>
                <span className="legend__sw" style={{ background: "var(--danger)" }} /> {t("qaPage.wrong")}
              </li>
              <li>
                <span className="legend__sw" style={{ background: "var(--warn)" }} /> {t("qaPage.unsure")}
              </li>
            </ul>
            <p className="panel__foot muted">{t("qaPage.foot")}</p>
          </div>
        </>
      )}
    </div>
  );
}

const ORDER = Object.keys(CLAIM_GROUP_LABEL);
function byGroupOrder(a: QaClaimStat, b: QaClaimStat): number {
  const ia = ORDER.indexOf(a.claim);
  const ib = ORDER.indexOf(b.claim);
  return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
}

function ClaimRow({ r }: { r: QaClaimStat }) {
  const n = r.ok + r.wrong + r.unsure;
  const few = n < 5;
  const acc = r.accuracy;
  const tone = acc == null ? "" : acc >= 0.8 ? "good" : acc >= 0.5 ? "mid" : "bad";
  return (
    <tr>
      <td>{r.label || CLAIM_GROUP_LABEL[r.claim] || r.claim}</td>
      <td className="qa-table__bar">
        <span
          className="qa-bar"
          role="img"
          aria-label={t("qaPage.barLabel", { ok: r.ok, wrong: r.wrong, unsure: r.unsure })}
          title={t("qaPage.barLabel", { ok: r.ok, wrong: r.wrong, unsure: r.unsure })}
        >
          {n > 0 && (
            <>
              <span className="qa-bar__seg qa-bar__seg--ok" style={{ flexGrow: r.ok }} />
              <span className="qa-bar__seg qa-bar__seg--wrong" style={{ flexGrow: r.wrong }} />
              <span className="qa-bar__seg qa-bar__seg--unsure" style={{ flexGrow: r.unsure }} />
            </>
          )}
        </span>
      </td>
      <td className="num readout">
        {r.ok} / {r.wrong} / {r.unsure}
      </td>
      <td className={`num readout qa-acc qa-acc--${tone}`}>
        {acc != null ? pct(acc) : <span className="faint">–</span>}
        {few && acc != null && (
          <span className="qa-acc__few" title={t("qaPage.few")}>
            *
          </span>
        )}
      </td>
    </tr>
  );
}
