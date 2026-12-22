// The 24 keys in the backend's spelling ("G# minor"), ordered around the Camelot wheel (1A, 1B, 2A ...).
import { keyName } from "./format";

const MINOR_BY_CAMELOT = ["G#", "D#", "A#", "F", "C", "G", "D", "A", "E", "B", "F#", "C#"];
const MAJOR_BY_CAMELOT = ["B", "F#", "C#", "G#", "D#", "A#", "F", "C", "G", "D", "A", "E"];

export interface KeyOption {
  value: string;
  label: string;
  camelot: string;
}

/** The 24 keys with their names in the current language. */
export const allKeys = (): KeyOption[] => MINOR_BY_CAMELOT.flatMap((minor, i) => {
  const n = i + 1;
  const major = MAJOR_BY_CAMELOT[i];
  return [
    { value: `${minor} minor`, label: `${n}A · ${keyName(`${minor} minor`)}`, camelot: `${n}A` },
    { value: `${major} major`, label: `${n}B · ${keyName(`${major} major`)}`, camelot: `${n}B` },
  ];
});
