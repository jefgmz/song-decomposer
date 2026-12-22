import { useRef } from "react";
import type { Channel, MixerStore } from "../../audio/mixer";
import { effectiveGain } from "../../audio/mixer";
import type { StemPlayer } from "../../audio/StemPlayer";
import { usePlayheadFrame } from "../../audio/usePlayer";
import { num } from "../../lib/format";
import { t } from "../../i18n";

function toDb(v: number): string {
  if (v <= 0.001) return "−∞";
  return num(20 * Math.log10(v), 1, { signed: true });
}

interface Props {
  name: string;
  color: string;
  channel: Channel;
  channels: Channel[];
  mixer: MixerStore;
  player: StemPlayer;
  peaks: number[] | undefined;
  sr: number;
  disabled: boolean;
}

/** The head of a track, as in a DAW: name, mute, solo and volume of one stem. */
export function StemHead({ name, color, channel: c, channels, mixer, player, peaks, sr, disabled }: Props) {
  const update = (patch: Partial<Channel>) => mixer.set(channels.map((x) => (x.id === c.id ? { ...x, ...patch } : x)));
  return (
    <div className="head" style={{ ["--strip" as string]: color }} role="group" aria-label={name}>
      <Meter player={player} peaks={peaks} sr={sr} gain={effectiveGain(c, channels)} />
      <span className="head__name">{name}</span>
      <button
        type="button"
        className="head__btn"
        aria-pressed={c.mute}
        aria-label={t("head.mute", { name })}
        title={t("head.mute", { name })}
        onClick={() => update({ mute: !c.mute })}
      >
        M
      </button>
      <button
        type="button"
        className="head__btn"
        aria-pressed={c.solo}
        aria-label={t("head.solo", { name })}
        title={t("head.soloTitle", { name })}
        onClick={(e) =>
          e.altKey ? mixer.set(channels.map((x) => ({ ...x, solo: x.id === c.id ? !c.solo : false }))) : update({ solo: !c.solo })
        }
      >
        S
      </button>
      <input
        type="range"
        className="head__fader"
        min={0}
        max={1.25}
        step={0.01}
        value={c.volume}
        disabled={disabled}
        onChange={(e) => update({ volume: Number(e.target.value) })}
        onDoubleClick={() => update({ volume: 1 })}
        aria-label={t("head.volume", { name })}
        aria-valuetext={`${toDb(c.volume)} dB`}
        title={t("head.volumeTitle", { db: toDb(c.volume) })}
      />
    </div>
  );
}

/** Level meter driven by peaks.json at the playhead (no audio analysis needed). */
function Meter({ player, peaks, sr, gain }: { player: StemPlayer; peaks: number[] | undefined; sr: number; gain: number }) {
  const fill = useRef<HTMLDivElement>(null);
  const level = useRef(0);
  usePlayheadFrame(player, (t) => {
    const playing = player.getSnapshot().playing;
    const target = playing && peaks ? Math.min(1, (peaks[Math.floor(t * sr)] ?? 0) * Math.min(1.25, gain)) : 0;
    // Fast attack, slow release, like a PPM.
    level.current = !playing ? 0 : target > level.current ? target : level.current * 0.9;
    if (fill.current) fill.current.style.transform = `scaleY(${level.current})`;
  });
  return (
    <div className="head__meter" aria-hidden="true">
      <div ref={fill} className="head__level" />
    </div>
  );
}
