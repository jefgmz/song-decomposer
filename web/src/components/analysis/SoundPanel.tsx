import { bandName } from "../../lib/bands";
import type { Sound } from "../../api/types";
import { tier } from "../../lib/confidence";
import { db, hz, ms, num, pct } from "../../lib/format";
import { STEM_COLOR, STEM_NAME, stemName } from "../../lib/vocab";
import { useElementWidth } from "../../hooks/useElementWidth";
import { ConfDots, MeasuredValue } from "../common/Confidence";
import { Review } from "../qa/Review";
import { t } from "../../i18n";
import { MissingSection, Panel, Stat, Summary, hedged, localize } from "./shared";

export function SoundPanel({ sound, bpm, skipped }: { sound: Sound | null | undefined; bpm: number | null; skipped?: string }) {
  if (!sound) {
    return (
      <Panel title={t("sound.title")}>
        <MissingSection what={t("sound.missing")} reason={skipped} />
      </Panel>
    );
  }
  const { spectral_balance: sb, stereo, sidechain: sc, dynamics, attributes } = sound;
  return (
    <div className="grid">
      <Panel title={t("sound.character")} className="span-12">
        <ul className="chips">
          {attributes.map((a) => (
            <li key={a.key} className={tier(a.confidence) === "low" ? "chip is-low" : "chip"} title={t("sound.confidence", { pct: pct(a.confidence) })}>
              <span className="chip__label">{a.label}</span>
              <span className="chip__value">{localize(a.value)}</span>
              {tier(a.confidence) === "low" && <span className="mv__low">?</span>}
            </li>
          ))}
        </ul>
        <Summary lines={sound.summary} />
      </Panel>

      <Panel
        title={t("sound.balance")}
        lead={t("sound.balanceLead")}
        className="span-7"
      >
        <SpectralBars bands={sb.bands} />
        <div className="stats stats--3">
          <Stat
            label={t("sound.tilt")}
            hint={attributes.find((a) => a.key === "brillo")?.value}
            claim="sound.brightness"
          >
            <span className="readout">{num(sb.tilt_db_per_oct, 1, { signed: true })} dB/oct</span>
          </Stat>
          <Stat label={t("sound.centroid")}>
            <span className="readout">{hz(sb.centroid_hz)}</span>
          </Stat>
          <Stat label={t("sound.crest")} hint={t("sound.punch", { pct: pct(dynamics.punch) })}>
            <span className="readout">{num(dynamics.crest_db, 1)} dB</span>
          </Stat>
        </div>
      </Panel>

      <Panel title={t("sound.sidechain")} className="span-5">
        <p className="sidechain__head">
          <MeasuredValue m={sc.detected} hedgeMedium>
            <strong>{sc.detected.value ? t("sound.pumping") : t("sound.noPumping")}</strong>
          </MeasuredValue>{" "}
          <ConfDots c={sc.detected.confidence} /> <Review claim="sound.sidechain" />
        </p>
        {sc.curve && sc.curve.length > 1 ? (
          <SidechainCurve curve={sc.curve} depth={sc.depth_db} releaseMs={sc.release_ms} bpm={bpm} color={sc.target ? STEM_COLOR[sc.target] : "var(--accent)"} />
        ) : (
          <p className="muted">{t("sound.noCurve")}</p>
        )}
        <div className="stats stats--3">
          <Stat label={t("sound.depth")}>
            <span className="readout">{sc.depth_db != null ? `${num(sc.depth_db, 1)} dB` : "–"}</span>
          </Stat>
          <Stat label={t("sound.release")}>
            <span className="readout">{sc.release_ms != null ? ms(sc.release_ms, 0, false) : "–"}</span>
          </Stat>
          <Stat label={t("sound.pumps")}>{sc.target ? STEM_NAME[sc.target] : "–"}</Stat>
        </div>
        {sc.detected.value && sc.depth_db != null && sc.release_ms != null && (
          <p className="panel__foot muted">
            {hedged(sc.detected.confidence, t("sound.recreate", { db: num(Math.abs(sc.depth_db), 0), ms: num(sc.release_ms, 0) }))}
            {t("sound.recreateWhere")}
          </p>
        )}
      </Panel>

      <Panel title={t("sound.stereoBands")} lead={t("sound.stereoBandsLead")} className="span-7">
        <StereoBars bands={stereo.by_band} />
      </Panel>

      <Panel title={t("sound.stereoDynamics")} className="span-5">
        <div className="stats">
          <Stat label={t("sound.width")}>
            <span className="readout">{num(stereo.width, 2)}</span>
          </Stat>
          <Stat label={t("sound.correlation")} hint={stereo.correlation < 0.3 ? t("sound.monoRisk") : t("sound.monoOk")}>
            <span className="readout">{num(stereo.correlation, 2, { signed: true })}</span>
          </Stat>
          <Stat label={t("sound.subMono")} m={stereo.sub_mono} claim="sound.sub_mono">
            {stereo.sub_mono.value ? t("claim.yes") : t("claim.no")}
          </Stat>
        </div>
        <h4 className="subhead">{t("sound.crestByStem")}</h4>
        <ul className="crest">
          {Object.entries(dynamics.per_stem).map(([s, v]) => (
            <li key={s}>
              <span className="crest__name">
                <span className="legend__sw" style={{ background: (STEM_COLOR as Record<string, string>)[s] ?? "var(--stem-mix)" }} />
                {stemName(s)}
              </span>
              <span className="crest__bar">
                <span style={{ transform: `scaleX(${Math.min(1, v.crest_db / 20)})`, background: (STEM_COLOR as Record<string, string>)[s] }} />
              </span>
              <span className="readout">{num(v.crest_db, 1)} dB</span>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}

function SpectralBars({ bands }: { bands: Sound["spectral_balance"]["bands"] }) {
  const R = Math.max(6, ...bands.map((b) => Math.abs(b.db))) * 1.3;
  return (
    <div className="spectral" role="img" aria-label={t("sound.spectralLabel", { list: bands.map((b) => `${bandName(b.name)} ${db(b.db)}`).join(", ") })}>
      <div className="spectral__plot">
        <span className="spectral__zero" />
        {bands.map((b) => {
          const h = (Math.abs(b.db) / R) * 50;
          return (
            <div key={b.name} className="spectral__col" title={`${bandName(b.name)} (${hz(b.lo_hz)}–${hz(b.hi_hz)}): ${db(b.db)}`}>
              <span
                className={b.db >= 0 ? "spectral__bar spectral__bar--up" : "spectral__bar spectral__bar--down"}
                style={b.db >= 0 ? { bottom: "50%", height: `${h}%` } : { top: "50%", height: `${h}%` }}
              />
              <span className="spectral__val readout" style={b.db >= 0 ? { bottom: `calc(50% + ${h}% + 2px)` } : { top: `calc(50% + ${h}% + 2px)` }}>
                {db(b.db)}
              </span>
            </div>
          );
        })}
      </div>
      <div className="spectral__axis">
        {bands.map((b) => (
          <span key={b.name}>
            <span className="spectral__name">{bandName(b.name)}</span>
            <span className="faint readout">{hz(b.lo_hz)}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

function StereoBars({ bands }: { bands: Sound["stereo"]["by_band"] }) {
  return (
    <ul className="stereo">
      {bands.map((b) => (
        <li key={b.name} title={t("sound.bandWidth", { band: bandName(b.name), range: `${hz(b.lo_hz)}–${hz(b.hi_hz)}`, width: num(b.width, 2) })}>
          <span className="stereo__name">{bandName(b.name)}</span>
          <span className="stereo__bar" aria-hidden="true">
            <span style={{ transform: `scaleX(${Math.max(0.02, b.width)})` }} />
          </span>
          <span className="readout stereo__val">{num(b.width, 2)}</span>
        </li>
      ))}
    </ul>
  );
}

interface CurveProps {
  curve: number[];
  depth: number | null;
  releaseMs: number | null;
  bpm: number | null;
  color: string;
}

/**
 * The gain over one quarter note from the kick, drawn as a ducking envelope. Once it has recovered, a fall
 * deeper than the ducking itself is not the compressor: the note ended. The line stops there and says so.
 */
function SidechainCurve({ curve: whole, depth, releaseMs, bpm, color }: CurveProps) {
  const [box, width] = useElementWidth<HTMLDivElement>(400);
  const W = Math.max(260, width);
  const H = 150;
  const PAD_L = 34;
  const PAD_B = 20;
  const quarterMs = bpm ? 60000 / bpm : null;
  const points = whole.length;
  const recovered = quarterMs && releaseMs != null ? Math.floor((releaseMs / quarterMs) * points) : points;
  const limit = Math.min(-3, depth ?? -3);
  let cut = whole.findIndex((v, i) => i >= recovered && v < limit);
  while (cut > recovered && whole[cut - 1] > whole[cut]) cut--; // back to where the fall starts
  const curve = cut > 1 ? whole.slice(0, cut + 1) : whole;
  const floor = Math.floor(Math.min(-1, ...curve) - 0.5);
  const x = (i: number) => PAD_L + (i / (points - 1)) * (W - PAD_L - 6);
  const y = (v: number) => 8 + (Math.min(0, v) / floor) * (H - PAD_B - 8);
  const line = curve.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  const area = `M${x(0)},${y(0)} ${curve.map((v, i) => `L${x(i)},${y(v)}`).join(" ")} L${x(curve.length - 1)},${y(0)} Z`;
  const gridDb = [0, Math.round(floor / 2), floor];
  return (
    <div ref={box}>
    <svg className="sidechain" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("sound.curveLabel")}>
      {gridDb.map((g) => (
        <g key={g}>
          <line x1={PAD_L} x2={W - 6} y1={y(g)} y2={y(g)} className="axis" />
          <text x={PAD_L - 6} y={y(g) + 4} textAnchor="end" className="tick-label">
            {num(g, 0)}
          </text>
        </g>
      ))}
      <path d={area} fill={color} opacity={0.18} />
      <path d={line} fill="none" stroke={color} strokeWidth={2.2} strokeLinejoin="round" />
      <line x1={x(0)} x2={x(0)} y1={4} y2={H - PAD_B} className="sidechain__kick" />
      {cut > 1 && (
        <g>
          <line x1={x(cut)} x2={x(cut)} y1={8} y2={H - PAD_B} className="axis axis--zero" />
          <text x={x(cut) + 6} y={H - PAD_B - 8} className="tick-label">
            {t("sound.noteEnds")}
          </text>
        </g>
      )}
      <text x={x(0) + 4} y={H - 6} className="tick-label">kick</text>
      <text x={W - 6} y={H - 6} textAnchor="end" className="tick-label">
        {quarterMs ? t("sound.quarterMs", { ms: num(quarterMs, 0) }) : t("sound.quarter")}
      </text>
      <text x={4} y={12} className="tick-label tick-label--muted">dB</text>
    </svg>
    </div>
  );
}
