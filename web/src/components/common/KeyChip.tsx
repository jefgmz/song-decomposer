import { t } from "../../i18n";
import { keyName } from "../../lib/format";

/** Key name plus its Camelot code. */
export function KeyChip({ musicalKey, camelot, dim }: { musicalKey: string | null; camelot: string | null; dim?: boolean }) {
  if (!musicalKey && !camelot) return <span className="faint">–</span>;
  return (
    <span className={dim ? "keychip keychip--dim" : "keychip"}>
      {camelot && (
        <span className="keychip__camelot readout" title={t("keyChip.camelot")}>
          {camelot}
        </span>
      )}
      {musicalKey && <span className="keychip__name">{keyName(musicalKey)}</span>}
    </span>
  );
}
