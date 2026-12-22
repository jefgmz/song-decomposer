import { useEffect, useState, useSyncExternalStore } from "react";
import { api } from "../api";
import type { Comparison } from "../api/types";
import type { AbSnapshot } from "./AbPlayer";
import { AbPlayer } from "./AbPlayer";

const SILENT = { url: null, duration: 0, gainDb: 0 };

/** One AbPlayer per comparison, created in an effect (safe under StrictMode) and destroyed with it. */
export function useAbPlayer(cmp: Comparison): { player: AbPlayer; snap: AbSnapshot } {
  const [placeholder] = useState(() => new AbPlayer({ a: SILENT, b: SILENT }));
  const [player, setPlayer] = useState<AbPlayer | null>(null);

  useEffect(() => {
    const side = (s: "a" | "b") => ({
      url: api.fileUrl(cmp[s].id, "stems/mix.mp3"),
      duration: cmp[s].duration_s,
      gainDb: cmp.gain_match_db[s],
    });
    const p = new AbPlayer({ a: side("a"), b: side("b") });
    setPlayer(p);
    return () => {
      p.destroy();
      setPlayer(null);
    };
  }, [cmp]);

  const active = player ?? placeholder;
  const snap = useSyncExternalStore(active.subscribe, active.getSnapshot);
  return { player: active, snap };
}
