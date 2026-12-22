// Producer vocabulary for every enum the report uses, in the current language (i18n/en.ts, i18n/es.ts).
import type { Section, SectionLabel, Stem, TransitionKind } from "../api/types";
import { labels } from "../i18n";
import { tier } from "./confidence";

export const STEM_NAME = labels<Stem>({
  drums: "stem.drums",
  bass: "stem.bass",
  vocals: "stem.vocals",
  other: "stem.other",
});
/** Short names for tight spots (mixer strips). */
export const STEM_SHORT = labels<Stem>({ drums: "stem.drums", bass: "stem.bass", vocals: "stem.vocals", other: "stemShort.other" });

export function stemName(s: string): string {
  return (STEM_NAME as Record<string, string>)[s] ?? s;
}

export const SECTION_NAME = labels<SectionLabel>({
  intro: "section.intro",
  build: "section.build",
  drop: "section.drop",
  breakdown: "section.breakdown",
  outro: "section.outro",
  verse: "section.verse",
  prechorus: "section.prechorus",
  chorus: "section.chorus",
  bridge: "section.bridge",
  section: "section.section",
});

export const TRANSITION_NAME = labels<TransitionKind>({
  kick_out: "transition.kick_out",
  drum_fill: "transition.drum_fill",
  riser: "transition.riser",
  filter_sweep: "transition.filter_sweep",
  impact: "transition.impact",
  drop: "transition.drop",
  stop: "transition.stop",
});

export const INSTRUMENT_NAME: Readonly<Record<string, string>> = labels({
  kick: "instrument.kick",
  snare: "instrument.snare",
  hihat: "instrument.hihat",
  perc: "instrument.perc",
});

export const PLACEMENT_NAME: Readonly<Record<string, string>> = labels({
  laid_back: "placement.laid_back",
  on_grid: "placement.on_grid",
  ahead: "placement.ahead",
});

export const TIMING_NAME: Readonly<Record<string, string>> = labels({
  quantized: "timing.quantized",
  lightly_humanized: "timing.lightly_humanized",
  human: "timing.human",
});

export const FEEL_NAME: Readonly<Record<string, string>> = labels({
  binary: "feel.binary",
  swing: "feel.swing",
  shuffle: "feel.shuffle",
  ternary: "feel.ternary",
});

export const POCKET_ROLE_NAME: Readonly<Record<string, string>> = labels({
  locked_to_kick: "pocket.locked_to_kick",
  offbeat: "pocket.offbeat",
  independent: "pocket.independent",
});
export const POCKET_ROLE_HINT: Readonly<Record<string, string>> = labels({
  locked_to_kick: "pocketHint.locked_to_kick",
  offbeat: "pocketHint.offbeat",
  independent: "pocketHint.independent",
});

export const MOVEMENT_NAME: Readonly<Record<string, string>> = labels({
  pedal: "movement.pedal",
  riff: "movement.riff",
  walking: "movement.walking",
  melodic: "movement.melodic",
});

export const SUB_OWNER_NAME: Readonly<Record<string, string>> = labels({
  kick: "subOwner.kick",
  bass: "subOwner.bass",
  shared: "subOwner.shared",
});

export const SWING_SOURCE_NAME: Readonly<Record<string, string>> = labels({
  hihat: "swingSource.hihat",
  perc: "swingSource.perc",
  snare: "swingSource.snare",
  kick: "swingSource.kick",
});

/** Section shades: lightness is energy (styles/base.css). Hues belong to the stems. */
export const SECTION_COLOR: Record<SectionLabel, string> = {
  intro: "var(--sec-intro)",
  outro: "var(--sec-intro)",
  build: "var(--sec-build)",
  prechorus: "var(--sec-build)",
  drop: "var(--sec-drop)",
  chorus: "var(--sec-drop)",
  breakdown: "var(--sec-breakdown)",
  bridge: "var(--sec-breakdown)",
  verse: "var(--sec-verse)",
  section: "var(--sec-verse)",
};

/** Sections whose shade is light enough to need dark text. */
export const BRIGHT: ReadonlySet<SectionLabel> = new Set(["drop", "chorus", "build", "prechorus"]);

/** Classes of a section block (styles/track.css): hatched when in doubt, dark text on the bright ones. */
export function sectionClass(s: Pick<Section, "label" | "confidence">): string {
  const low = tier(s.confidence) === "low";
  return ["tl__section", low && "tl__section--low", BRIGHT.has(s.label) && "tl__section--bright"].filter(Boolean).join(" ");
}

export const STEM_COLOR: Record<Stem, string> = {
  drums: "var(--stem-drums)",
  bass: "var(--stem-bass)",
  vocals: "var(--stem-vocals)",
  other: "var(--stem-other)",
};
