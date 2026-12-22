import type { ReactNode } from "react";
import type { Bassline, KeyReport } from "../../api/types";
import { tier } from "../../lib/confidence";
import { keyName, noteName, pct } from "../../lib/format";
import { MOVEMENT_NAME } from "../../lib/vocab";
import { ConfDots, MeasuredValue } from "../common/Confidence";
import { KeyChip } from "../common/KeyChip";
import { MissingSection, Panel, Stat, Summary } from "./shared";
import { t, tn } from "../../i18n";

const PCS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const FLAT_TO_SHARP: Record<string, string> = { Db: "C#", Eb: "D#", Gb: "F#", Ab: "G#", Bb: "A#" };
const MINOR = [0, 2, 3, 5, 7, 8, 10];
const MAJOR = [0, 2, 4, 5, 7, 9, 11];

function scaleOf(key: string | undefined): { tonic: number; tones: Set<number> } | null {
  if (!key) return null;
  const [n, mode] = key.split(" ");
  const tonic = PCS.indexOf(FLAT_TO_SHARP[n] ?? n);
  if (tonic < 0) return null;
  const steps = mode === "minor" ? MINOR : MAJOR;
  return { tonic, tones: new Set(steps.map((s) => (tonic + s) % 12)) };
}

interface Props {
  bassline: Bassline | null | undefined;
  keyReport: KeyReport | null | undefined;
  skipped?: string;
  /** The piano roll panel. */
  roll: ReactNode;
}

export function BassPanel({ bassline, keyReport, skipped, roll }: Props) {
  if (!bassline) {
    return (
      <Panel title={t("bass.title")}>
        <MissingSection what={t("bass.missing")} reason={skipped} />
      </Panel>
    );
  }
  const scale = scaleOf(keyReport?.key.value);
  const hist = PCS.map((pc) => ({ pc, v: bassline.root_histogram[pc] ?? bassline.root_histogram[pc.replace("#", "♯")] ?? 0 }));
  const max = Math.max(0.01, ...hist.map((h) => h.v));
  const top = [...hist].sort((a, b) => b.v - a.v)[0];

  return (
    <div className="grid">
      <Panel title={t("bass.line")} className="span-5">
        <div className="stats">
          <Stat label={t("bass.movement")} m={bassline.movement} claim="bassline.movement">
            {MOVEMENT_NAME[bassline.movement.value] ?? bassline.movement.value}
          </Stat>
          <Stat label={t("bass.range")}>
            <span className="readout">
              {noteName(bassline.range[0])}–{noteName(bassline.range[1])}
            </span>
          </Stat>
          <Stat label={t("bass.notesInMid")} claim="bassline.notes">
            <span className="readout">{bassline.notes}</span>
          </Stat>
          <Stat label={t("bass.topNote")}>
            <span className="readout">{noteName(top.pc)}</span> <span className="muted">{pct(top.v)}</span>
          </Stat>
        </div>
        <div className="keysupport">
          <h4 className="subhead">{t("bass.keyAsk")}</h4>
          {keyReport ? (
            bassline.key_support && bassline.key_support !== keyReport.key.value ? (
              <p>
                {tn("bass.suggests", {
                  key: <strong>{keyName(bassline.key_support)}</strong>,
                  detected: (
                    <MeasuredValue m={keyReport.key}>
                      <KeyChip musicalKey={keyReport.key.value} camelot={keyReport.camelot} />
                    </MeasuredValue>
                  ),
                })}
              </p>
            ) : (
              <p>
                {scale && top.v > 0 && PCS.indexOf(top.pc) === scale.tonic
                  ? t("bass.onTonic", { note: noteName(top.pc) })
                  : t("bass.noOther")}{" "}
                <MeasuredValue m={keyReport.key}>
                  <KeyChip musicalKey={keyReport.key.value} camelot={keyReport.camelot} />
                </MeasuredValue>
                <ConfDots c={keyReport.key.confidence} />
                {tier(keyReport.key.confidence) === "low" && (
                  <span className="muted">{t("bass.lowKey")}</span>
                )}
              </p>
            )
          ) : (
            <p className="muted">{t("bass.noKey")}</p>
          )}
        </div>
        <Summary lines={bassline.summary} />
      </Panel>

      <Panel
        title={t("bass.notes")}
        lead={scale ? t("bass.notesLeadKey", { key: keyName(keyReport!.key.value) }) : t("bass.notesLead")}
        className="span-7"
      >
        <div className="roots" role="img" aria-label={t("bass.histLabel", { list: hist.filter((h) => h.v > 0).map((h) => `${h.pc} ${pct(h.v)}`).join(", ") })}>
          {hist.map(({ pc, v }, i) => {
            const inKey = scale?.tones.has(i);
            const tonic = scale?.tonic === i;
            return (
              <div key={pc} className={["roots__col", inKey && "roots__col--inkey", tonic && "roots__col--tonic"].filter(Boolean).join(" ")} title={`${noteName(pc)}: ${pct(v)}`}>
                <span className="roots__val readout">{v >= 0.01 ? pct(v) : ""}</span>
                <span className="roots__bar" style={{ height: `${(v / max) * 100}%` }} />
                <span className="roots__name">{noteName(pc)}</span>
              </div>
            );
          })}
        </div>
      </Panel>

      {roll}
    </div>
  );
}
