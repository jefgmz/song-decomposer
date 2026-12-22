// State of the mixer strips, outside React: the deck draws every strip, and other panels can read or mute one.

export interface Channel {
  id: string; // stem id or "mix"
  volume: number; // linear 0..1.25
  mute: boolean;
  solo: boolean;
}

export function effectiveGain(ch: Channel, all: Channel[]): number {
  const anySolo = all.some((c) => c.solo);
  if (anySolo) return ch.solo ? ch.volume : 0;
  return ch.mute ? 0 : ch.volume;
}

export class MixerStore {
  private channels: Channel[] = [];
  private listeners = new Set<() => void>();

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  get = (): Channel[] => this.channels;
  set = (channels: Channel[]): void => {
    this.channels = channels;
    this.listeners.forEach((l) => l());
  };

  reset(ids: string[]): void {
    this.set(ids.map((id) => ({ id, volume: 1, mute: false, solo: false })));
  }

  /** Null when there is no such strip (e.g. only the mix is available). */
  muted(id: string): boolean | null {
    return this.channels.find((c) => c.id === id)?.mute ?? null;
  }
  toggleMute(id: string): void {
    this.set(this.channels.map((c) => (c.id === id ? { ...c, mute: !c.mute } : c)));
  }
}
