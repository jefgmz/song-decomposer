import { Link } from "react-router-dom";
import { t, tn } from "../i18n";

export function NotFoundPage() {
  return (
    <div className="page page--narrow">
      <h1 className="page-title">{t("notFound.title")}</h1>
      <p className="muted">
        {tn("notFound.body", { link: <Link to="/">{t("notFound.link")}</Link> })}
      </p>
    </div>
  );
}
