import type { Arrangement } from "../../api/types";
import { tier } from "../../lib/confidence";
import { pct, time } from "../../lib/format";
import { SECTION_COLOR, STEM_COLOR, TRANSITION_NAME, stemName } from "../../lib/vocab";
import { ConfDots } from "../common/Confidence";
import { Icon } from "../common/Icon";
import { t } from "../../i18n";
import { Review } from "../qa/Review";
import { MissingSection, Panel } from "./shared";

interface Props {
  arrangement: Arrangement | null | undefined;
  skipped?: string;
  onSeek: (t: number) => void;
  /** Seek and play. */
  onListen: (t: number) => void;
}

export function ArrangementPanel({ arrangement, skipped, onSeek, onListen }: Props) {
  if (!arrangement) {
    return (
      <Panel title={t("arr.title")}>
        <MissingSection what={t("arr.missing")} reason={skipped} />
      </Panel>
    );
  }
  return (
    <div className="grid">
      <Panel
        title={t("arr.sections")}
        lead={t("arr.lead", { n: arrangement.phrase_bars })}
        className="span-8"
      >
        <div className="table-scroll" role="region" aria-label={t("arr.tableLabel")} tabIndex={0}>
        <table className="table sections">
          <thead>
            <tr>
              <th scope="col">{t("arr.colSection")}</th>
              <th scope="col">{t("arr.colBars")}</th>
              <th scope="col" className="num">{t("arr.colStart")}</th>
              <th scope="col">{t("arr.colEnergy")}</th>
              <th scope="col">{t("arr.colInOut")}</th>
              <th scope="col">
                <span className="visually-hidden">{t("arr.colConfidence")}</span>
              </th>
              <th scope="col" className="sections__review">
                <span className="visually-hidden">{t("arr.colReview")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {arrangement.sections.map((s) => (
              <tr key={s.index} className={tier(s.confidence) === "low" ? "is-low" : undefined}>
                <td>
                  <span className="sections__name">
                    <button
                      type="button"
                      className="listen"
                      onClick={() => onListen(s.start_s)}
                      aria-label={t("arr.listenSection", { name: s.name, time: time(s.start_s) })}
                      title={t("arr.listenHere")}
                    >
                      <Icon name="play" size={12} />
                    </button>
                    <button type="button" className="seclink" style={{ ["--sec" as string]: SECTION_COLOR[s.label] }} onClick={() => onSeek(s.start_s)}>
                      {s.name}
                    </button>
                  </span>
                </td>
                <td className="readout">
                  {s.start_bar + 1}–{s.end_bar} <span className="faint">({s.end_bar - s.start_bar})</span>
                  {s.variations?.length ? (
                    <span className="sections__var faint">{t("arr.variation", { bars: s.variations.map((b) => b + 1).join(", ") })}</span>
                  ) : null}
                </td>
                <td className="num readout">{time(s.start_s)}</td>
                <td>
                  <span className="energy" title={t("arr.energy", { pct: pct(s.energy) })}>
                    <span style={{ transform: `scaleX(${s.energy})` }} />
                  </span>
                </td>
                <td>
                  <span className="inout">
                    {s.layers_in.map((l) => (
                      <span key={"in" + l} className="inout__chip inout__chip--in" style={{ ["--c" as string]: (STEM_COLOR as Record<string, string>)[l] }}>
                        + {stemName(l)}
                      </span>
                    ))}
                    {s.layers_out.map((l) => (
                      <span key={"out" + l} className="inout__chip inout__chip--out" style={{ ["--c" as string]: (STEM_COLOR as Record<string, string>)[l] }}>
                        − {stemName(l)}
                      </span>
                    ))}
                    {!s.layers_in.length && !s.layers_out.length && <span className="faint">{t("arr.noChange")}</span>}
                  </span>
                </td>
                <td>
                  <ConfDots c={s.confidence} />
                </td>
                <td className="sections__review">
                  <Review claim={`arrangement.section:${s.index}`} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </Panel>
      <Panel title={t("arr.transitions")} className="span-4">
        {arrangement.transitions.length ? (
          <ol className="transitions">
            {arrangement.transitions.map((tr, i) => (
              <li key={i} className={tier(tr.confidence) === "low" ? "transitions__item is-dim" : "transitions__item"}>
                <span className="transitions__when">
                  <button type="button" className="transitions__time readout" onClick={() => onSeek(tr.time_s)} aria-label={t("arr.goTo", { time: time(tr.time_s) })}>
                    {time(tr.time_s)}
                  </button>
                  <button
                    type="button"
                    className="listen"
                    onClick={() => onListen(leadIn(arrangement, tr.bar, tr.time_s))}
                    aria-label={t("arr.listenTransition", { bar: tr.bar + 1 })}
                    title={t("arr.listenBefore")}
                  >
                    <Icon name="play" size={12} />
                  </button>
                </span>
                <div className="transitions__body">
                  <span className="transitions__kind">
                    {TRANSITION_NAME[tr.kind] ?? tr.kind} <span className="faint">{t("arr.barShort", { bar: tr.bar + 1 })}</span> <ConfDots c={tr.confidence} />
                  </span>
                  <span className="transitions__desc muted">{tr.description}</span>
                  <Review claim={`arrangement.transition:${i}`} />
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">{t("arr.noTransitions")}</p>
        )}
      </Panel>
    </div>
  );
}

/** Two bars before a transition: it is heard coming. */
function leadIn(arrangement: Arrangement, bar: number, at: number): number {
  const s = arrangement.bars[Math.max(0, bar - 2)]?.start_s;
  return s != null && s < at ? s : Math.max(0, at - 4);
}
