import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { SongReport } from "../../api/types";
import { STEMS } from "../../api/types";
import { bpm, num, pctValue, trackTitle } from "../../lib/format";
import { t, tn } from "../../i18n";
import { readStored, writeStored } from "../../lib/storage";
import { STEM_COLOR, STEM_NAME } from "../../lib/vocab";
import { describeError } from "../common/ErrorState";
import { Icon } from "../common/Icon";
import type { IconName } from "../common/Icon";
import { BundleButton } from "../track/BundleButton";
import { Review } from "../qa/Review";
import { Panel } from "./shared";

interface Item {
  path: string;
  title: string;
  what: string;
  ableton: string;
  fl: string;
  icon: IconName;
  color?: string;
}

function items(report: SongReport): Item[] {
  const a = report.artifacts ?? {};
  const has = (p: string) => Object.values(a).includes(p);
  const out: Item[] = [];
  if (has("drums.mid") || a.drums_midi)
    out.push({
      path: a.drums_midi ?? "drums.mid",
      title: "drums.mid",
      what: t("dl.drums.what"),
      ableton: t("dl.drums.ableton"),
      fl: t("dl.drums.fl"),
      icon: "midi",
    });
  if (has("drums_quantized.mid") || a.drums_quantized_midi)
    out.push({
      path: a.drums_quantized_midi ?? "drums_quantized.mid",
      title: "drums_quantized.mid",
      what: t("dl.quantized.what"),
      ableton: t("dl.quantized.ableton"),
      fl: t("dl.quantized.fl"),
      icon: "midi",
    });
  if (has("groove_template.mid") || a.groove_template_midi)
    out.push({
      path: a.groove_template_midi ?? "groove_template.mid",
      title: "groove_template.mid",
      what: t("dl.template.what"),
      ableton: t("dl.template.ableton"),
      fl: t("dl.template.fl"),
      icon: "midi",
    });
  if (report.bassline || has("bass.mid") || a.bass_midi)
    out.push({
      path: a.bass_midi ?? "bass.mid",
      title: "bass.mid",
      what: t("dl.bass.what"),
      ableton: t("dl.bass.ableton"),
      fl: t("dl.bass.fl"),
      icon: "midi",
    });
  if (has("groove.json") || a.groove_json)
    out.push({
      path: a.groove_json ?? "groove.json",
      title: "groove.json",
      what: t("dl.grooveJson.what"),
      ableton: t("dl.grooveJson.ableton"),
      fl: t("dl.grooveJson.fl"),
      icon: "file",
    });
  if ((report.separation ?? "").startsWith("demucs"))
    for (const s of STEMS)
      out.push({
        path: `stems/${s}.mp3`,
        title: `${STEM_NAME[s]} (stems/${s}.mp3)`,
        what: t("dl.stem.what"),
        ableton: t("dl.stem.ableton"),
        fl: t("dl.stem.fl"),
        icon: "wave",
        color: STEM_COLOR[s],
      });
  out.push({
    path: "report.md",
    title: "report.md",
    what: t("dl.report.what"),
    ableton: t("dl.report.open"),
    fl: t("dl.report.open"),
    icon: "file",
  });
  return out;
}

/** Where MIDI bar 1 sits against the audio. New analyses: bar 1 contains the audio start (≤ 0). */
function alignmentText(barOne: number): string {
  const msText = `${num(Math.abs(barOne) * 1000, 0)} ms`;
  if (Math.abs(barOne) < 0.0005) return t("dl.alignSame");
  if (barOne < 0) return t("dl.alignBefore", { ms: msText });
  // Older analyses: bar 1 fell after the audio start.
  return t("dl.alignAfter", { ms: msText });
}

const DAWS = { live: "Ableton Live", fl: "FL Studio" };
type Daw = keyof typeof DAWS;
const isDaw = (v: unknown): v is Daw => typeof v === "string" && v in DAWS;

export function DownloadsPanel({ jobId, report }: { jobId: string; report: SongReport }) {
  const [daw, setDaw] = useState<Daw>(() => readStored("sd.daw", isDaw, "live"));
  const list = items(report);
  const barOne = report.alignment?.bar_one_audio_s;
  const bpmText = report.tempo ? bpm(Math.round(report.tempo.bpm.value * 10) / 10) : t("dl.trackTempo");
  return (
    <div className="grid">
      <Panel title={t("dl.forDaw")} className="span-8">
        <fieldset className="segmented">
          <legend className="visually-hidden">{t("dl.whichDaw")}</legend>
          {Object.entries(DAWS).map(([k, name]) => (
            <label key={k}>
              <input
                type="radio"
                name="daw"
                value={k}
                checked={daw === k}
                onChange={() => {
                  setDaw(k as Daw);
                  writeStored("sd.daw", k);
                }}
              />
              <span>{name}</span>
            </label>
          ))}
        </fieldset>
        <div className="bundle-card">
          <div className="bundle-card__text">
            <span className="downloads__title">{t("dl.bundleTitle")}</span>
            <span className="downloads__what">
              {t("dl.bundleWhat")}
              {daw === "live" ? t("dl.bundleAls") : ""}
            </span>
            <span className="downloads__how">
              {tn(daw === "live" ? "dl.howLive" : "dl.howFl", { bpm: <strong className="readout">{bpmText}</strong> })}
            </span>
          </div>
          <BundleButton jobId={jobId} filename={report.source.file} />
        </div>
        {barOne != null && (
          <p className="align-note">
            <Icon name="info" size={16} />
            <span>{alignmentText(barOne)}</span>
          </p>
        )}
        <h4 className="subhead">{t("dl.loose")}</h4>
        <ul className="downloads">
          {list.map((it) => {
            const url = api.fileUrl(jobId, it.path);
            return (
              <li key={it.path} className="downloads__item">
                <span className="downloads__icon" style={it.color ? { color: it.color } : undefined}>
                  <Icon name={it.icon} size={20} />
                </span>
                <div className="downloads__text">
                  <span className="downloads__title">
                    {it.title}
                    {it.title === "drums.mid" && <Review claim="drums.kick" />}
                  </span>
                  <span className="downloads__what">{it.what}</span>
                  <span className="downloads__how">{daw === "live" ? it.ableton : it.fl}</span>
                </div>
                <a
                  className="btn btn--sm"
                  href={url ?? undefined}
                  download
                  aria-disabled={url ? undefined : "true"}
                  onClick={(e) => !url && e.preventDefault()}
                  title={url ? t("dl.downloadFile", { path: it.path }) : t("bundle.demo")}
                >
                  <Icon name="download" size={15} /> {t("dl.download")}
                </a>
              </li>
            );
          })}
        </ul>
      </Panel>
      <Panel
        title={t("dl.applyGroove")}
        lead={t("dl.applyLead")}
        className="span-4"
      >
        <GrooveApply jobId={jobId} hasGroove={!!report.groove} />
      </Panel>
    </div>
  );
}

function GrooveApply({ jobId, hasGroove }: { jobId: string; hasGroove: boolean }) {
  const [file, setFile] = useState<File | null>(null);
  const [amount, setAmount] = useState(80);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ url: string; name: string } | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => () => {
    if (result) URL.revokeObjectURL(result.url);
  }, [result]);

  if (!hasGroove) return <p className="muted">{t("dl.noGroove")}</p>;

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    setResult(null);
    try {
      const blob = await api.grooveApply(jobId, file, amount / 100);
      if (api.mock) setMessage({ tone: "info", text: await blob.text() });
      else setResult({ url: URL.createObjectURL(blob), name: `${trackTitle(file.name)}_groove.mid` });
    } catch (e) {
      const d = describeError(e);
      setMessage({ tone: "error", text: `${d.title}. ${d.detail}` });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="groove-apply"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <div className="groove-apply__file">
        <button type="button" className="btn btn--sm" onClick={() => input.current?.click()}>
          <Icon name="midi" size={15} /> {file ? t("dl.changeMidi") : t("dl.chooseMidi")}
        </button>
        <span className={file ? "groove-apply__name" : "groove-apply__name faint"}>{file ? file.name : t("dl.noFile")}</span>
        <input
          ref={input}
          type="file"
          accept=".mid,.midi,audio/midi"
          className="visually-hidden"
          tabIndex={-1}
          onChange={(e) => {
            const f = e.target.files?.[0] ?? null;
            setFile(f);
            setResult(null);
            setMessage(null);
            e.target.value = "";
          }}
        />
      </div>
      <label className="groove-apply__amount">
        <span>
          {tn("dl.amount", { value: <strong className="readout">{pctValue(amount, 0)}</strong> })}
        </span>
        <input type="range" min={0} max={100} step={5} value={amount} onChange={(e) => setAmount(Number(e.target.value))} />
        <span className="groove-apply__scale faint" aria-hidden="true">
          <span>{t("dl.yourMidi")}</span>
          <span>{t("dl.trackGroove")}</span>
        </span>
      </label>
      <button type="submit" className="btn btn--primary" disabled={!file || busy}>
        {busy ? t("dl.applying") : t("dl.applyGroove")}
      </button>
      {result && (
        <a className="btn" href={result.url} download={result.name}>
          <Icon name="download" size={15} /> {t("dl.downloadName", { name: result.name })}
        </a>
      )}
      {message && (
        <p className={`notice notice--${message.tone}`} role={message.tone === "error" ? "alert" : "status"}>
          {message.text}
        </p>
      )}
    </form>
  );
}
