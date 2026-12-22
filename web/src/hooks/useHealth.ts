import { useCallback, useEffect, useState } from "react";
import { LOCKED_EVENT, api } from "../api";
import type { Health } from "../api/types";

export type HealthState = { kind: "loading" } | { kind: "locked" } | { kind: "ok"; health: Health } | { kind: "down" };

/** GET /api/health every 15 s (every 4 s while it is down, to notice the backend coming back). */
export function useHealth(): { state: HealthState; recheck: () => void } {
  const [state, setState] = useState<HealthState>({ kind: "loading" });
  const [round, setRound] = useState(0);
  const recheck = useCallback(() => setRound((n) => n + 1), []);
  useEffect(() => {
    window.addEventListener(LOCKED_EVENT, recheck);
    return () => window.removeEventListener(LOCKED_EVENT, recheck);
  }, [recheck]);
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const check = async () => {
      let down = false;
      try {
        const health = await api.health();
        if (alive) setState(health.locked ? { kind: "locked" } : { kind: "ok", health });
      } catch {
        down = true;
        if (alive) setState({ kind: "down" });
      }
      if (alive) timer = setTimeout(check, down ? 4000 : 15000);
    };
    void check();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [round]);
  return { state, recheck };
}
