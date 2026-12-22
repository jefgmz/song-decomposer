import type { ReliabilityRow } from "../../api/types";
import { labels, t } from "../../i18n";
import { pct } from "../../lib/format";

/** The genres of the reference datasets (GTZAN). */
const GENRE_NAME: Readonly<Record<string, string>> = labels({
  blues: "genre.blues",
  classical: "genre.classical",
  country: "genre.country",
  disco: "genre.disco",
  hiphop: "genre.hiphop",
  jazz: "genre.jazz",
  metal: "genre.metal",
  pop: "genre.pop",
  reggae: "genre.reggae",
  rock: "genre.rock",
});
const NEAR: Readonly<Record<string, string>> = labels({
  "tempo.bpm": "rel.nearTempo",
  key: "rel.nearKey",
});

/** What each kind of claim is worth: how often it was right where the answer is known, or that nobody has checked. */
export function ReliabilityTable({ rows }: { rows: ReliabilityRow[] }) {
  return (
    <ul className="rel">
      {rows.map((r) => (
        <li key={r.claim} className="rel__row">
          <div>
            <h3 className="rel__name">{r.label}</h3>
            <p className="rel__meaning">{r.meaning}</p>
          </div>
          <Score r={r} />
          <div className="rel__basis">
            <p>
              {r.basis_text}
              {r.n ? t("rel.cases", { n: r.n }) : ""}.{r.near != null && NEAR[r.claim] ? t("rel.near", { pct: pct(r.near), what: NEAR[r.claim] }) : ""}
            </p>
            {r.electronic && (
              <p className="rel__genres">
                {t("rel.electronic", { n: r.electronic.n, pct: pct(r.electronic.right) })}
                {r.electronic.near != null && NEAR[r.claim] ? t("rel.electronicNear", { pct: pct(r.electronic.near), what: NEAR[r.claim] }) : ""}.
              </p>
            )}
            <Genres genres={r.genres} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function Score({ r }: { r: ReliabilityRow }) {
  if (r.basis === "standard") return <p className="rel__score rel__score--word">{t("rel.exact")}</p>;
  if (r.right == null) return <p className="rel__score rel__score--word faint">{t("rel.unmeasured")}</p>;
  return (
    <div className="rel__score">
      <p className="rel__pct">{pct(r.right)}</p>
      <div className="rel__bar" role="img" aria-label={t("rel.right", { pct: pct(r.right) })}>
        <span style={{ width: `${r.right * 100}%` }} />
      </div>
    </div>
  );
}

function Genres({ genres }: { genres: Record<string, number> }) {
  const sorted = Object.entries(genres).sort((a, b) => b[1] - a[1]);
  if (sorted.length < 4) return null;
  const say = (list: [string, number][]) => list.map(([g, v]) => `${GENRE_NAME[g] ?? g} ${pct(v)}`).join(", ");
  return (
    <p className="rel__genres">
      {t("rel.genres", { best: say(sorted.slice(0, 3)), worst: say(sorted.slice(-2).reverse()) })}
    </p>
  );
}
