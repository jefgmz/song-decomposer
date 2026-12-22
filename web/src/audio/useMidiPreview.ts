import { useEffect, useRef } from "react";
import type { Note } from "../api/types";
import type { RollKind } from "../lib/notes";
import { MidiPreview } from "./MidiPreview";
import type { StemPlayer } from "./StemPlayer";

/** Synth over the transcribed notes while `on`, following the player. */
export function useMidiPreview(player: StemPlayer, notes: Note[], kind: RollKind, on: boolean, volume: number): void {
  const preview = useRef<MidiPreview | null>(null);
  const level = useRef(volume);
  level.current = volume;
  useEffect(() => {
    if (!on) return;
    const p = new MidiPreview(player, notes, kind, level.current);
    preview.current = p;
    return () => {
      p.destroy();
      preview.current = null;
    };
  }, [player, notes, kind, on]);
  useEffect(() => preview.current?.setVolume(volume), [volume]);
}
