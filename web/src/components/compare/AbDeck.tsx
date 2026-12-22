import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { Comparison } from "../../api/types";
import type { AbPlayer, AbSnapshot, Side } from "../../audio/AbPlayer";
import { usePlayheadFrame } from "../../audio/usePlayer";
import type { SharedSection } from "../../lib/compare";
import { barPosition } from "../../lib/compare";
import { isTyping } from "../../lib/dom";
import { db, time, trackTitle } from "../../lib/format";
import { sectionAt } from "../../lib/timeline";
import { SECTION_COLOR } from "../../lib/vocab";
import { Icon } from "../common/Icon";
import { t } from "../../i18n";
import { SIDES, SIDE_COLOR, SIDE_NAME } from "./sides";

interface Props {
  cmp: Comparison;
  player: AbPlayer;
  snap: AbSnapshot;
  shared: SharedSection[];
}

/** Level-matched A/B: one transport, two tracks, only one audible. */
export function AbDeck({ cmp, player, snap, shared }: Props) {
  // X switches sides from anywhere; space plays, unless a control has the focus.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return;
      if (e.key === "x" || e.key === "X") {
        e.preventDefault();
        player.switch();
      } else if (e.code === "Space" && !(e.target instanceof HTMLElement && e.target.closest("button, a, input, [role=region]"))) {
        e.preventDefault();
        player.toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [player]);

  const activeFailed = snap.failed.includes(snap.active);
  const gains = cmp.gain_match_db;
  const status = !snap.playable
    ? api.mock
      ? t("ab.demo")
      : t("ab.loadError")
    : snap.failed.length
      ? t(snap.failed[0] === "a" ? "ab.loadErrorA" : "ab.loadErrorB")
      : snap.load === "loading"
        ? t("ab.loading")
        : t("ab.matched", { a: db(gains.a), b: db(gains.b) });

  return (
    <section className="ab" aria-label={t("ab.label")}>
      <div className="ab__main">
        <button
          type="button"
          className="play"
          onClick={() => player.toggle()}
          disabled={!snap.playable || activeFailed}
          aria-label={snap.playing ? t("ab.pause") : t("ab.play")}
          title={snap.playing ? t("ab.pause") : t("ab.play")}
        >
          <Icon name={snap.playing ? "pause" : "play"} size={18} />
        </button>
        <div className="ab__sides" role="group" aria-label={t("ab.which")}>
          {SIDES.map((s) => (
            <SideButton key={s} side={s} cmp={cmp} player={player} active={snap.active === s} />
          ))}
        </div>
        <button type="button" className="btn" onClick={() => player.switch()} aria-keyshortcuts="X" title={t("ab.switchTitle")}>
          <Icon name="swap" size={16} /> {t("ab.switch")} <kbd className="kbd">X</kbd>
        </button>
      </div>

      {shared.length > 0 ? (
        <div className="ab__jumps" role="group" aria-labelledby="ab-jumps">
          <span id="ab-jumps" className="ab__jumps-label">
            {t("ab.jumpBoth")}
          </span>
          {shared.map((s) => (
            <button
              key={s.key}
              type="button"
              className="jump"
              style={{ ["--sec" as string]: SECTION_COLOR[s.a.label] }}
              onClick={() => player.seek({ a: s.a.start_s, b: s.b.start_s })}
              title={t("ab.jumpTitle", { a: time(s.a.start_s), b: time(s.b.start_s) })}
            >
              {s.name}
            </button>
          ))}
        </div>
      ) : (
        <p className="ab__status">
          {cmp.a.sections.length && cmp.b.sections.length
            ? t("ab.noShared")
            : t("ab.noArrangement")}
        </p>
      )}
      <p className="ab__status">{status}</p>
      <span className="visually-hidden" role="status">
        {t("ab.playing", { side: SIDE_NAME[snap.active] })}
      </span>
    </section>
  );
}

function SideButton({ side, cmp, player, active }: { side: Side; cmp: Comparison; player: AbPlayer; active: boolean }) {
  const data = cmp[side];
  const clock = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState({ bar: 1, section: "" });
  usePlayheadFrame(player, () => {
    const at = player.time(side);
    if (clock.current) clock.current.textContent = time(at);
    const bar = Math.floor(barPosition(data, at)) + 1;
    const section = sectionAt(data.sections, at)?.name ?? "";
    setPos((p) => (p.bar === bar && p.section === section ? p : { bar, section }));
  });
  return (
    <button
      type="button"
      className={active ? "ab__side ab__side--on" : "ab__side"}
      style={{ ["--c" as string]: SIDE_COLOR[side] }}
      aria-pressed={active}
      onClick={() => player.switchTo(side)}
    >
      <span className="ab__side-name">{side === "b" && cmp.profile ? t("ab.typicalRef") : SIDE_NAME[side]}</span>
      <span className="ab__side-title">{trackTitle(data.filename)}</span>
      <span className="ab__side-pos">
        <span ref={clock} className="readout">
          0:00
        </span>
        {data.total_bars > 0 && <span className="readout">{t("ab.bar", { bar: Math.min(pos.bar, data.total_bars) })}</span>}
        {pos.section && <span>{pos.section}</span>}
      </span>
    </button>
  );
}
