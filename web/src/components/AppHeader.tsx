import { Link, NavLink } from "react-router-dom";
import { api } from "../api";
import { useHealthState } from "../hooks/healthContext";
import type { MsgKey } from "../i18n";
import { useT } from "../i18n";
import { LangSwitch } from "./common/LangSwitch";

const PAGES: { to: string; label: MsgKey }[] = [
  { to: "/", label: "nav.library" },
  { to: "/comparar", label: "nav.compare" },
  { to: "/qa", label: "nav.qa" },
];

export function AppHeader() {
  const { t } = useT();
  return (
    <header className="app-header">
      <Link to="/" className="brand" aria-label={t("app.homeLabel")}>
        <BrandMark />
        <span className="brand__name" translate="no">
          Song Decomposer
        </span>
      </Link>
      <nav className="app-nav" aria-label={t("app.nav")}>
        {PAGES.map((p) => (
          <NavLink key={p.to} to={p.to} end={p.to === "/"} className={({ isActive }) => (isActive ? "app-nav__link app-nav__link--on" : "app-nav__link")}>
            {t(p.label)}
          </NavLink>
        ))}
      </nav>
      <div className="app-header__right">
        {api.mock && <span className="mock-flag">{t("app.mock")}</span>}
        <Health />
        <LangSwitch />
      </div>
    </header>
  );
}

/** Says something only when it changes what the producer can expect. */
function Health() {
  const h = useHealthState();
  const { t } = useT();
  if (h.kind === "down")
    return (
      <span className="health health--down" role="status">
        {t("health.down")}
      </span>
    );
  if (h.kind !== "ok") return null;
  const { separator, queue } = h.health;
  if (queue > 0)
    return (
      <span className="health" role="status">
        {t("health.queue", { n: queue })}
      </span>
    );
  if (separator !== "demucs")
    return (
      <span className="health" title={t("health.noStemsHint")}>
        {t("health.noStems")}
      </span>
    );
  return null;
}

/** One column of a song, taken apart: the four stems. */
export function BrandMark({ size = 26 }: { size?: number }) {
  const parts = [
    [2, 15, 7, "var(--stem-drums)"],
    [8.5, 9, 13, "var(--stem-bass)"],
    [15, 4, 12, "var(--stem-vocals)"],
    [21.5, 11, 9, "var(--stem-other)"],
  ] as const;
  return (
    <svg width={size} height={size} viewBox="0 0 28 26" aria-hidden="true">
      {parts.map(([x, y, h, c]) => (
        <rect key={x} x={x} y={y} width="4.5" height={h} rx="1" fill={c} />
      ))}
    </svg>
  );
}
