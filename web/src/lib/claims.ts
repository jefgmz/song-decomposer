// Catalog of the claims a report makes that the producer can review by ear (docs/api.md §3).
// One source of truth for the <Review> controls, the QA progress and the list of reviewed claims.
import type { SectionLabel, SongReport, TransitionKind } from "../api/types";
import { labels, t } from "../i18n";
import { keyName, num, pctValue } from "./format";
import { allKeys } from "./keys";
import {
  FEEL_NAME,
  MOVEMENT_NAME,
  POCKET_ROLE_NAME,
  SECTION_NAME,
  STEM_NAME,
  SUB_OWNER_NAME,
  TRANSITION_NAME,
} from "./vocab";

export interface Option {
  value: string;
  label: string;
}

export type CorrectionSpec =
  | { kind: "text"; placeholder?: string }
  | { kind: "number"; unit?: string; placeholder?: string; step?: number }
  | {
      kind: "select";
      options: Option[];
      /** Adds "Other…" with a free text input. */
      free?: boolean;
      /** Adds an optional "starts at bar N" field (sections). */
      bar?: boolean;
    };

export interface ClaimSpec {
  id: string;
  /** ClaimId prefix before ":" (groups the summary). */
  group: string;
  /** Label for lists ("Tempo", "Section 3: Drop 1"), in the current language. */
  label: string;
  /** What the report says, in the form a correction would use ("G# minor", "125", "drop, bar 33"). */
  claimed: string;
  /** What the report says, for humans. */
  claimedLabel: string;
  correction: CorrectionSpec;
  /** Track section (`#id` on the track page) where the claim is shown. */
  where: string;
  /** Where to start listening for this claim, in seconds. */
  listenFrom?: number;
}

/** Label of each ClaimId group, in report order. The backend's QaSummary also brings labels. */
export const CLAIM_GROUP_LABEL: Readonly<Record<string, string>> = labels({
  "tempo.bpm": "claimGroup.tempo.bpm",
  key: "claimGroup.key",
  "groove.feel": "claimGroup.groove.feel",
  "groove.swing_16": "claimGroup.groove.swing_16",
  "patterns.best": "claimGroup.patterns.best",
  "voices.snare": "claimGroup.voices.snare",
  "pocket.role": "claimGroup.pocket.role",
  "arrangement.section": "claimGroup.arrangement.section",
  "arrangement.transition": "claimGroup.arrangement.transition",
  "roles.protagonist": "claimGroup.roles.protagonist",
  "roles.sub_owner": "claimGroup.roles.sub_owner",
  "sound.sidechain": "claimGroup.sound.sidechain",
  "sound.sub_mono": "claimGroup.sound.sub_mono",
  "sound.brightness": "claimGroup.sound.brightness",
  "bassline.movement": "claimGroup.bassline.movement",
  "bassline.notes": "claimGroup.bassline.notes",
  "drums.kick": "claimGroup.drums.kick",
});

export function claimGroup(id: string): string {
  return id.split(":")[0];
}

const opts = (rec: Record<string, string>, keys?: string[]): Option[] =>
  (keys ?? Object.keys(rec)).map((value) => ({ value, label: rec[value] ?? value }));

const SECTION_LABELS: SectionLabel[] = ["intro", "build", "drop", "breakdown", "outro", "verse", "prechorus", "chorus", "bridge"];
const TRANSITION_KINDS: TransitionKind[] = ["kick_out", "drum_fill", "riser", "filter_sweep", "impact", "drop", "stop"];

// Option values are what a review stores (and golden.yaml exports): they stay the same in every language.
// "no existe" and "sí" predate the English UI and are kept so earlier reviews still read back.
const sectionOptions = (): Option[] => SECTION_LABELS.map((l) => ({ value: l, label: SECTION_NAME[l] }));
const transitionOptions = (): Option[] => [
  { value: "no existe", label: t("claim.noTransition") },
  ...TRANSITION_KINDS.map((k) => ({ value: k, label: TRANSITION_NAME[k] })),
];
const yesNo = (): Option[] => [
  { value: "sí", label: t("claim.yes") },
  { value: "no", label: t("claim.no") },
];

function brightnessOf(report: SongReport): { claimed: string; label: string } | null {
  const s = report.sound;
  if (!s) return null;
  const attr = s.attributes.find((a) => ["brillo", "brightness", "tone", "color"].includes(a.key));
  const tilt = s.spectral_balance.tilt_db_per_oct;
  const tiltText = `${num(tilt, 1, { signed: true })} dB/oct`;
  if (attr) return { claimed: attr.value, label: `${attr.value} (${tiltText})` };
  const word = tilt < -4.5 ? t("claim.dark") : tilt > -3 ? t("claim.bright") : t("claim.neutral");
  return { claimed: word, label: `${word} (${tiltText})` };
}

/** Every reviewable claim this report makes, in page order, labelled in the current language. Missing sections simply add no claims. */
export function buildClaims(report: SongReport): ClaimSpec[] {
  const out: ClaimSpec[] = [];
  const { tempo, key, groove, patterns, pocket, voices, arrangement, roles, sound, bassline } = report;

  if (tempo) {
    const v = num(tempo.bpm.value, 1, { trim: true });
    out.push({
      id: "tempo.bpm",
      group: "tempo.bpm",
      label: t("claim.tempo"),
      claimed: String(Math.round(tempo.bpm.value * 10) / 10),
      claimedLabel: `${v} BPM`,
      correction: { kind: "number", unit: "BPM", placeholder: "126", step: 0.1 },
      where: "top",
    });
  }
  if (key) {
    out.push({
      id: "key",
      group: "key",
      label: t("claim.key"),
      claimed: key.key.value,
      claimedLabel: `${keyName(key.key.value)} (${key.camelot})`,
      correction: { kind: "select", options: allKeys().map(({ value, label }) => ({ value, label })) },
      where: "top",
    });
  }
  if (groove) {
    out.push({
      id: "groove.feel",
      group: "groove.feel",
      label: t("claim.feel"),
      claimed: groove.feel.value,
      claimedLabel: FEEL_NAME[groove.feel.value] ?? groove.feel.value,
      correction: { kind: "select", options: opts(FEEL_NAME, ["binary", "ternary"]) },
      where: "top",
    });
  }
  if (groove?.swing_16) {
    out.push({
      id: "groove.swing_16",
      group: "groove.swing_16",
      label: t("claim.swing16"),
      claimed: String(Math.round(groove.swing_16.value * 10) / 10),
      claimedLabel: pctValue(groove.swing_16.value),
      correction: { kind: "number", unit: "%", placeholder: "54", step: 0.5 },
      where: "groove",
    });
  }
  if (patterns?.best) {
    const { value, note } = patterns.best;
    const best = patterns.matches.find((m) => m.key === value) ?? patterns.matches[0];
    out.push({
      id: "patterns.best",
      group: "patterns.best",
      label: t("claim.pattern"),
      claimed: value,
      claimedLabel: best?.label ?? note ?? value,
      correction: { kind: "select", options: patterns.matches.map((m) => ({ value: m.key, label: m.label })), free: true },
      where: "top",
    });
  }
  if (voices?.length) {
    const snare = voices.find((v) => v.role === "snare");
    out.push({
      id: "voices.snare",
      group: "voices.snare",
      label: CLAIM_GROUP_LABEL["voices.snare"],
      claimed: snare ? t("claim.snareClaimed", { n: snare.hits }) : t("claim.noSnareClaimed"),
      claimedLabel: snare ? t("claim.snareLabel", { hits: snare.hits, n: voices.length - 1 }) : t("claim.noSnare"),
      correction: { kind: "text", placeholder: t("claim.snarePlaceholder") },
      where: "groove",
    });
  }
  if (pocket) {
    out.push({
      id: "pocket.role",
      group: "pocket.role",
      label: CLAIM_GROUP_LABEL["pocket.role"],
      claimed: pocket.role.value,
      claimedLabel: POCKET_ROLE_NAME[pocket.role.value] ?? pocket.role.value,
      correction: { kind: "select", options: opts(POCKET_ROLE_NAME) },
      where: "groove",
    });
  }
  if (arrangement) {
    for (const s of arrangement.sections) {
      out.push({
        id: `arrangement.section:${s.index}`,
        group: "arrangement.section",
        label: t("claim.section", { n: s.index + 1, name: s.name }),
        claimed: t("claim.sectionClaimed", { label: s.label, bar: s.start_bar + 1 }),
        claimedLabel: t("claim.sectionLabel", { name: s.name, bar: s.start_bar + 1 }),
        correction: { kind: "select", options: sectionOptions(), bar: true },
        where: "arreglo",
        listenFrom: s.start_s,
      });
    }
    arrangement.transitions.forEach((tr, i) => {
      // Start two bars early: a transition is heard coming.
      const lead = arrangement.bars[Math.max(0, tr.bar - 2)]?.start_s;
      out.push({
        id: `arrangement.transition:${i}`,
        group: "arrangement.transition",
        label: t("claim.transition", { bar: tr.bar + 1 }),
        claimed: t("claim.transitionClaimed", { kind: tr.kind, bar: tr.bar + 1 }),
        claimedLabel: t("claim.transitionLabel", { kind: TRANSITION_NAME[tr.kind] ?? tr.kind, bar: tr.bar + 1 }),
        correction: { kind: "select", options: transitionOptions(), free: true },
        where: "arreglo",
        listenFrom: lead != null && lead < tr.time_s ? lead : Math.max(0, tr.time_s - 4),
      });
    });
  }
  if (roles) {
    out.push({
      id: "roles.protagonist",
      group: "roles.protagonist",
      label: CLAIM_GROUP_LABEL["roles.protagonist"],
      claimed: roles.protagonist.value,
      claimedLabel: STEM_NAME[roles.protagonist.value] ?? roles.protagonist.value,
      correction: { kind: "select", options: opts(STEM_NAME) },
      where: "roles",
    });
    out.push({
      id: "roles.sub_owner",
      group: "roles.sub_owner",
      label: CLAIM_GROUP_LABEL["roles.sub_owner"],
      claimed: roles.low_end.sub_owner.value,
      claimedLabel: SUB_OWNER_NAME[roles.low_end.sub_owner.value] ?? roles.low_end.sub_owner.value,
      correction: { kind: "select", options: opts(SUB_OWNER_NAME) },
      where: "roles",
    });
  }
  if (sound) {
    const sc = sound.sidechain;
    const scText = sc.detected.value
      ? [
          t("claim.yesWord"),
          sc.depth_db != null ? `${num(-Math.abs(sc.depth_db), 0)} dB` : null,
          sc.release_ms != null ? t("claim.release", { ms: num(sc.release_ms, 0) }) : null,
        ]
          .filter(Boolean)
          .join(", ")
      : t("claim.noWord");
    out.push({
      id: "sound.sidechain",
      group: "sound.sidechain",
      label: CLAIM_GROUP_LABEL["sound.sidechain"],
      claimed: scText,
      claimedLabel: scText.charAt(0).toUpperCase() + scText.slice(1),
      correction: { kind: "text", placeholder: t("claim.sidechainPlaceholder") },
      where: "sonido",
    });
    out.push({
      id: "sound.sub_mono",
      group: "sound.sub_mono",
      label: CLAIM_GROUP_LABEL["sound.sub_mono"],
      claimed: sound.stereo.sub_mono.value ? "sí" : "no",
      claimedLabel: sound.stereo.sub_mono.value ? t("claim.yes") : t("claim.no"),
      correction: { kind: "select", options: yesNo() },
      where: "sonido",
    });
    const b = brightnessOf(report);
    if (b)
      out.push({
        id: "sound.brightness",
        group: "sound.brightness",
        label: CLAIM_GROUP_LABEL["sound.brightness"],
        claimed: b.claimed,
        claimedLabel: b.label,
        correction: { kind: "text", placeholder: t("claim.brightnessPlaceholder") },
        where: "sonido",
      });
  }
  if (bassline) {
    out.push({
      id: "bassline.movement",
      group: "bassline.movement",
      label: CLAIM_GROUP_LABEL["bassline.movement"],
      claimed: bassline.movement.value,
      claimedLabel: MOVEMENT_NAME[bassline.movement.value] ?? bassline.movement.value,
      correction: { kind: "select", options: opts(MOVEMENT_NAME) },
      where: "bajo",
    });
    out.push({
      id: "bassline.notes",
      group: "bassline.notes",
      label: CLAIM_GROUP_LABEL["bassline.notes"],
      claimed: t("claim.bassNotesClaimed", { n: bassline.notes, lo: bassline.range[0], hi: bassline.range[1] }),
      claimedLabel: t("claim.bassNotesLabel", { n: bassline.notes, lo: bassline.range[0], hi: bassline.range[1] }),
      correction: { kind: "text", placeholder: t("claim.bassNotesPlaceholder") },
      where: "bajo",
    });
  }
  const a = report.artifacts ?? {};
  if (a.drums_midi || Object.values(a).includes("drums.mid")) {
    out.push({
      id: "drums.kick",
      group: "drums.kick",
      label: CLAIM_GROUP_LABEL["drums.kick"],
      claimed: t("claim.kicksClaimed"),
      claimedLabel: t("claim.kicksLabel"),
      correction: { kind: "text", placeholder: t("claim.kicksPlaceholder") },
      where: "descargas",
    });
  }
  return out;
}

export const VERDICT_NAME = labels({ ok: "verdict.ok", wrong: "verdict.wrong", unsure: "verdict.unsure" });

/** Human text of a stored correction: option labels instead of raw values where we know them. */
export function correctionLabel(spec: ClaimSpec | undefined, correction: string | null | undefined): string {
  if (!correction) return "";
  if (!spec || spec.correction.kind !== "select") return correction;
  const [head, ...rest] = correction.split(", ");
  const opt = spec.correction.options.find((o) => o.value === head);
  // "compás 33" (Spanish UI) and "bar 33" (English UI) read the same in either language.
  const bars = rest.map((part) => part.replace(/^(?:compás|compas|bar)\s+(\d+)$/i, (_, n: string) => t("review.barWord", { bar: n })));
  return opt ? [opt.label, ...bars].join(", ") : correction;
}
