import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";

export interface Preview {
  /** The song that is loaded, playing or paused. */
  id: string | null;
  playing: boolean;
  /** 0..1 along the song. */
  position: number;
  failed: string | null;
  toggle: (id: string) => void;
  /** Play from a point (0..1). */
  playFrom: (id: string, position: number) => void;
}

/** One audio element for the whole library: playing a song stops the previous one. */
export function usePreview(): Preview {
  const audio = useRef<HTMLAudioElement | null>(null);
  const start = useRef(0);
  const [id, setId] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [failed, setFailed] = useState<string | null>(null);
  const current = useRef<string | null>(null);

  useEffect(() => {
    const el = new Audio();
    el.preload = "none";
    audio.current = el;
    const seekToStart = () => {
      if (start.current > 0 && Number.isFinite(el.duration)) el.currentTime = start.current * el.duration;
      start.current = 0;
    };
    const progress = () => {
      if (start.current === 0 && el.duration > 0) setPosition(el.currentTime / el.duration);
    };
    const onPlay = () => setPlaying(true);
    const onStop = () => setPlaying(false);
    const onError = () => {
      if (!el.getAttribute("src")) return;
      setPlaying(false);
      setFailed(current.current);
    };
    el.addEventListener("loadedmetadata", seekToStart);
    el.addEventListener("timeupdate", progress);
    el.addEventListener("play", onPlay);
    el.addEventListener("pause", onStop);
    el.addEventListener("ended", onStop);
    el.addEventListener("error", onError);
    return () => {
      el.pause();
      el.removeAttribute("src");
      audio.current = null;
    };
  }, []);

  const playFrom = useCallback((song: string, at: number) => {
    const el = audio.current;
    const url = api.fileUrl(song, "stems/mix.mp3");
    if (!el || !url) return;
    setFailed(null);
    setPosition(at);
    if (current.current === song && el.duration > 0) {
      el.currentTime = at * el.duration;
    } else {
      current.current = song;
      setId(song);
      start.current = at;
      el.src = url;
    }
    // Rejected when another play() replaces it, or when the file fails (the error event says so).
    el.play().catch(() => {});
  }, []);

  const toggle = useCallback(
    (song: string) => {
      const el = audio.current;
      if (!el) return;
      if (current.current !== song) playFrom(song, 0);
      else if (el.paused) el.play().catch(() => {});
      else el.pause();
    },
    [playFrom],
  );

  return { id, playing, position, failed, toggle, playFrom };
}
