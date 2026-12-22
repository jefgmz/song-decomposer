import { useState } from "react";
import { api } from "../../api";
import { trackTitle } from "../../lib/format";
import { t } from "../../i18n";
import { Icon } from "../common/Icon";

/**
 * Downloads bundle.zip. The backend builds it on demand (~10 s for a 6-minute song), so the button
 * fetches it as a blob with a busy state and then hands it to the browser.
 */
export function BundleButton({ jobId, filename, primary = true }: { jobId: string; filename: string; primary?: boolean }) {
  const url = api.bundleUrl(jobId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const download = async () => {
    if (!url || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error(res.status === 404 ? t("bundle.unavailable") : t("bundle.failed"));
      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition") ?? "";
      const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
      const name = m ? decodeURIComponent(m[1] ?? m[2]) : t("bundle.fileName", { name: trackTitle(filename) });
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 10_000);
    } catch (e) {
      setError(e instanceof TypeError ? t("bundle.offline") : e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="bundle-btn">
      <button
        type="button"
        className={primary ? "btn btn--primary" : "btn"}
        onClick={() => void download()}
        disabled={!url || busy}
        aria-busy={busy || undefined}
        title={url ? t("bundle.title") : t("bundle.demo")}
      >
        {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="download" size={16} />}
        {busy ? t("bundle.busy") : t("bundle.download")}
      </button>
      {busy && <span className="bundle-btn__hint muted" role="status">{t("bundle.hint")}</span>}
      {error && (
        <span className="bundle-btn__hint bundle-btn__hint--error" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}
