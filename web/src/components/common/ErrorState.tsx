import type { ReactNode } from "react";
import { ApiError } from "../../api";
import { t } from "../../i18n";
import { Icon } from "./Icon";

/** Turns any error into an explanation with a way out, in the current language. */
export function describeError(e: unknown): { title: string; detail: string } {
  if (e instanceof ApiError) {
    if (e.offline)
      return {
        title: t("error.offlineTitle"),
        detail: t("error.offlineDetail"),
      };
    if (e.status === 404) return { title: t("error.notFound"), detail: e.message };
    return { title: t("error.failed"), detail: e.message };
  }
  return { title: t("error.unknown"), detail: e instanceof Error ? e.message : String(e) };
}

export function ErrorState({ error, onRetry, children }: { error: unknown; onRetry?: () => void; children?: ReactNode }) {
  const { title, detail } = describeError(error);
  return (
    <div className="error-state" role="alert">
      <Icon name="alert" size={22} />
      <div>
        <p className="error-state__title">{title}</p>
        <p className="error-state__detail">{detail}</p>
        <div className="error-state__actions">
          {onRetry && (
            <button type="button" className="btn btn--sm" onClick={onRetry}>
              <Icon name="retry" size={15} /> {t("common.retry")}
            </button>
          )}
          {children}
        </div>
      </div>
    </div>
  );
}
