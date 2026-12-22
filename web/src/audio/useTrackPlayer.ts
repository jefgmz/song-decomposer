import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Peaks, SongReport, Stem } from "../api/types";
import { STEMS } from "../api/types";
import type { Source } from "./StemPlayer";
import { useStemPlayer } from "./usePlayer";

/** Which audio files to stream: the four stems when they exist, otherwise stems/mix.mp3. */
function pickSources(jobId: string, report: SongReport, peaks: Peaks | null, stemsFailed: boolean): Source[] {
  const fromPeaks = peaks ? STEMS.filter((s) => peaks.stems[s]) : [];
  const hasStems = peaks ? fromPeaks.length > 0 : (report.separation ?? "").startsWith("demucs");
  const stems: Stem[] = peaks ? fromPeaks : hasStems ? [...STEMS] : [];
  const out: Source[] = [];
  if (hasStems && !stemsFailed) {
    for (const s of stems) {
      const url = api.fileUrl(jobId, `stems/${s}.mp3`);
      if (url) out.push({ id: s, url });
    }
    if (out.length) return out;
  }
  const mix = api.fileUrl(jobId, "stems/mix.mp3");
  return mix ? [{ id: "mix", url: mix }] : [];
}

/** Player for a track: stems when available, the mix as fallback (also when every stem fails to load). */
export function useTrackPlayer(jobId: string, report: SongReport, peaks: Peaks | null): TrackPlayer {
  const duration = peaks?.duration_s ?? report.source.duration_s;
  const [stemsFailed, setStemsFailed] = useState(false);
  const sources = useMemo(() => pickSources(jobId, report, peaks, stemsFailed), [jobId, report, peaks, stemsFailed]);
  const { player, snap } = useStemPlayer(sources, duration);
  useEffect(() => {
    if (snap.load === "error" && sources.some((s) => s.id !== "mix")) setStemsFailed(true);
  }, [snap.load, sources]);
  return { player, snap, sources, duration };
}

export type TrackPlayer = ReturnType<typeof useStemPlayer> & { sources: Source[]; duration: number };
