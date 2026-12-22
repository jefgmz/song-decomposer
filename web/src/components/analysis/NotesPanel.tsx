import type { SongReport } from "../../api/types";
import { ConfidenceLegend } from "../common/Confidence";
import { labels, t } from "../../i18n";
import { Panel } from "./shared";

const ANALYZER_NAME: Readonly<Record<string, string>> = labels({
  loudness: "analyzer.loudness",
  separation: "analyzer.separation",
  key: "analyzer.key",
  drums: "analyzer.drums",
  grid: "analyzer.grid",
  voices: "analyzer.voices",
  groove: "analyzer.groove",
  patterns: "analyzer.patterns",
  pocket: "analyzer.pocket",
  arrangement: "analyzer.arrangement",
  roles: "analyzer.roles",
  sound: "analyzer.sound",
  bassline: "analyzer.bassline",
});

export function NotesPanel({ report }: { report: SongReport }) {
  const skipped = Object.entries(report.skipped ?? {});
  const notes = report.notes ?? [];
  return (
    <div className="grid">
      <Panel title={t("notes.howTo")} className="span-4">
        <ConfidenceLegend />
        <p className="panel__foot muted">{t("notes.hover")}</p>
      </Panel>
      <Panel title={t("notes.title")} className="span-8">
        {notes.length ? (
          <ul className="notes">
            {notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        ) : (
          <p className="muted">{t("notes.none")}</p>
        )}
        {skipped.length > 0 && (
          <>
            <h4 className="subhead">{t("notes.skipped")}</h4>
            <ul className="notes notes--skipped">
              {skipped.map(([k, why]) => (
                <li key={k}>
                  <strong>{ANALYZER_NAME[k] ?? k}:</strong> {why}
                </li>
              ))}
            </ul>
          </>
        )}
        <p className="panel__foot faint">
          {t("notes.foot", {
            generator: report.generator,
            schema: report.schema_version,
            separation: report.separation ?? t("notes.noSeparation"),
            drums: report.drum_method ?? "–",
          })}
        </p>
      </Panel>
    </div>
  );
}
