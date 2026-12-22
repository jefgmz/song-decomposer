// Types for the HTTP API and the SongReport. Source of truth: docs/api.md and the backend's
// exporters/report.py. Every report section is optional in the UI: old analyses or skipped analyzers
// must not break a screen.

export interface Measured<T> {
  value: T;
  confidence: number;
  unit: string | null;
  note: string | null;
}

// ------------------------------------------------------------------ API

export type JobStatus = "queued" | "running" | "done" | "error";

export interface Job {
  id: string;
  filename: string;
  status: JobStatus;
  stage: string | null;
  progress: number;
  created_at: string;
  finished_at: string | null;
  /** With `status: "done"` it is a warning: a re-analysis failed and the previous result was kept. */
  error: string | null;
  duration_s: number | null;
}

export interface JobSummary extends Job {
  bpm: number | null;
  key: string | null;
  camelot: string | null;
  pattern: string | null;
  lufs: number | null;
  /** 0-100 per column (up to 120) and stem. Null when the analysis has no arrangement or roles. */
  shape: SongShape | null;
}

export type SongShape = Record<Stem, number[]>;

export interface Health {
  /** The app is open to the network and this browser has not given the key: nothing else is known. */
  locked?: boolean;
  version: string;
  separator: "demucs" | "hpss";
  device: "cuda" | "mps" | "cpu";
  queue: number;
}

export interface Peaks {
  sr_peaks: number;
  duration_s: number;
  stems: Partial<Record<"mix" | Stem, number[]>>;
}

// ------------------------------------------------------------------ existing report sections

export interface SourceInfo {
  file: string;
  duration_s: number;
  sample_rate: number;
  fingerprint: string;
}

export interface TempoReport {
  bpm: Measured<number>;
  alternatives_bpm: number[];
  click_locked: Measured<boolean>;
  drift_ms: number;
  first_downbeat_s: Measured<number>;
  time_signature: string;
  /** time_signature with its confidence. Older analyses assumed 4/4 and do not have it. */
  metre?: Measured<string> | null;
  anchor: string;
}

export interface KeyReport {
  key: Measured<string>;
  camelot: string;
  alternatives: string[];
}

export interface LoudnessReport {
  integrated_lufs: Measured<number>;
  true_peak_dbtp: number;
  lra_lu: number;
  plr_db: number;
  crest_db: number;
}

export type DrumInstrument = "kick" | "snare" | "hihat" | "perc";
export type Placement = "laid_back" | "on_grid" | "ahead";
export type TimingStyle = "quantized" | "lightly_humanized" | "human";

export interface PositionStat {
  step: number;
  label: string;
  count: number;
  offset_ms: number;
  jitter_ms: number;
  velocity: number;
}

export interface InstrumentGroove {
  instrument: DrumInstrument | string;
  hits: number;
  offset_ms: Measured<number>;
  placement: Placement | string;
  jitter_ms: number;
  /** Of this instrument alone (older analyses do not have it). */
  swing_16?: Measured<number> | null;
  positions: PositionStat[];
  ghost_notes: number | null;
}

export interface GrooveTemplate {
  steps_per_beat: number;
  beats_per_bar: number;
  offsets_beats: number[];
  velocities: number[];
  has_data: boolean[];
  reference_bpm: number;
}

export interface GrooveReport {
  feel: Measured<string>;
  /** Null when there are too few sixteenths, or the feel is ternary. */
  swing_16: Measured<number> | null;
  swing_8: Measured<number> | null;
  swing_source: string | null;
  humanization_ms: Measured<number>;
  timing_style: Measured<TimingStyle | string>;
  instruments: InstrumentGroove[];
  relative_offsets_ms: Record<string, Measured<number>>;
  accent_profile: Record<string, number[]>;
  template: GrooveTemplate;
}

export interface PatternMatch {
  key: string;
  label: string;
  family: string;
  score: number;
}

export interface PatternReport {
  best: Measured<string> | null;
  matches: PatternMatch[];
  dominant: Record<string, number[]>;
  variation_bars: number[];
  active_bars: number;
  hat_rolls: { count: number; subdivisions: string[] };
  bar_rotation_steps: number;
  /** 3 when the feel is ternary: `dominant` then has 3 steps per beat. */
  steps_per_beat?: number;
  beats_per_bar?: number;
  /** What kick, snare and hats play, in words. Always there, also when no known pattern fits. */
  description?: string;
}

export interface PocketReport {
  bass_onsets: number;
  lock_ratio: Measured<number>;
  /** Null when no bass note lands with the kick. */
  pocket_ms: Measured<number> | null;
  offbeat_ratio: number;
  role: Measured<"locked_to_kick" | "offbeat" | "independent" | string>;
}

export interface VoiceGroup {
  role: "snare" | "perc" | string;
  hits: number;
  centroid_hz: number;
  noisiness: number;
  role_score: number;
  occupancy: number[];
}

// ------------------------------------------------------------------ new sections (docs/api.md §2)

export type Stem = "drums" | "bass" | "vocals" | "other";
export const STEMS: readonly Stem[] = ["drums", "bass", "vocals", "other"];

export type SectionLabel =
  | "intro"
  | "build"
  | "drop"
  | "breakdown"
  | "outro"
  | "verse"
  | "prechorus"
  | "chorus"
  | "bridge"
  | "section";

export interface BarInfo {
  index: number;
  start_s: number;
  end_s: number;
  energy: number;
  layers: Record<Stem, number>;
  kick: boolean;
}

export interface Section {
  index: number;
  label: SectionLabel;
  name: string;
  start_bar: number;
  end_bar: number;
  start_s: number;
  end_s: number;
  energy: number;
  confidence: number;
  layers_in: string[];
  layers_out: string[];
  /** Bars (0-based) where something changes inside the section (merged same-label sections). Optional. */
  variations?: number[];
}

export type TransitionKind =
  | "kick_out"
  | "drum_fill"
  | "riser"
  | "filter_sweep"
  | "impact"
  | "drop"
  | "stop";

export interface Transition {
  bar: number;
  time_s: number;
  kind: TransitionKind;
  description: string;
  confidence: number;
}

export interface Arrangement {
  bars: BarInfo[];
  sections: Section[];
  transitions: Transition[];
  phrase_bars: number;
  form: string;
  energy_curve: number[];
}

export interface StemRole {
  stem: Stem;
  share: number;
  presence: number;
  character: string;
}

export interface Roles {
  protagonist: Measured<Stem>;
  stems: StemRole[];
  by_section: { section_index: number; lead: Stem; ranking: { stem: Stem; share: number }[] }[];
  by_bar: Record<Stem, number[]>;
  low_end: {
    sub_owner: Measured<"kick" | "bass" | "shared">;
    kick_bass_overlap_db: number;
  };
  summary: string[];
}

export interface Band {
  name: string;
  lo_hz: number;
  hi_hz: number;
}

export interface Sound {
  spectral_balance: {
    bands: (Band & { db: number })[];
    tilt_db_per_oct: number;
    centroid_hz: number;
  };
  stereo: {
    width: number;
    by_band: (Band & { width: number })[];
    sub_mono: Measured<boolean>;
    correlation: number;
  };
  sidechain: {
    detected: Measured<boolean>;
    depth_db: number | null;
    release_ms: number | null;
    target: Stem | null;
    curve: number[] | null;
  };
  dynamics: { crest_db: number; punch: number; per_stem: Record<string, { crest_db: number }> };
  attributes: { key: string; label: string; value: string; confidence: number }[];
  summary: string[];
}

export interface Bassline {
  notes: number;
  range: [string, string];
  root_histogram: Record<string, number>;
  movement: Measured<"pedal" | "riff" | "walking" | "melodic">;
  key_support: string | null;
  summary: string[];
}

// ------------------------------------------------------------------ the report

export interface SongReport {
  schema_version: string;
  generator: string;
  source: SourceInfo;
  separation: string | null;
  drum_method: string | null;
  analyzers: Record<string, string>;
  tempo?: TempoReport | null;
  key?: KeyReport | null;
  loudness?: LoudnessReport | null;
  groove?: GrooveReport | null;
  patterns?: PatternReport | null;
  pocket?: PocketReport | null;
  voices?: VoiceGroup[];
  alignment?: { bar_one_audio_s: number } | null;
  arrangement?: Arrangement | null;
  roles?: Roles | null;
  sound?: Sound | null;
  bassline?: Bassline | null;
  artifacts?: Record<string, string>;
  skipped?: Record<string, string>;
  notes?: string[];
}

// ------------------------------------------------------------------ QA by ear (docs/api.md §3)

export type Verdict = "ok" | "wrong" | "unsure";

export interface ClaimReview {
  verdict: Verdict;
  /** The correct value according to the producer ("A minor", "125", "breakdown", "no"). */
  correction?: string | null;
  note?: string | null;
  /** What the report said when the claim was reviewed (sent by the UI). */
  claimed?: string | null;
}

export interface Annotations {
  /** Key = ClaimId ("tempo.bpm", "arrangement.section:3", ...). */
  claims: Record<string, ClaimReview>;
  genre?: string | null;
  free_notes?: string | null;
  /** Analyzer versions of the report under review. Sent back exactly as received: 409 if the track was re-analyzed. */
  analyzers?: Record<string, string>;
  /** Reviews of values the current analysis no longer reports (set by the backend). */
  archived?: unknown[];
  /** Set by the backend. */
  updated_at?: string | null;
}

export interface QaClaimStat {
  claim: string;
  label: string;
  ok: number;
  wrong: number;
  unsure: number;
  accuracy: number | null;
}

export interface QaSummary {
  /** Songs with at least one reviewed claim. */
  songs: number;
  reviewed: number;
  by_claim: QaClaimStat[];
}

// ------------------------------------------------------------------ reliability (docs/api.md §6)

export type ReliabilityGrade = "alta" | "media" | "baja" | "sin medir";

export interface ReliabilityRow {
  /** ClaimId group, or "loudness", "tempo.metre", "tempo.downbeat". */
  claim: string;
  label: string;
  meaning: string;
  basis: "songs" | "drummers" | "standard" | "rendered" | "synthetic" | "none";
  basis_text: string;
  grade: ReliabilityGrade;
  /** Share of right answers, when measured. */
  right: number | null;
  /** Share of right or musically close answers (half/double tempo, relative key). */
  near: number | null;
  n: number | null;
  genres: Record<string, number>;
  levels: { from: number; to: number; n: number; right: number }[];
  /** The same, on electronic music only (house, techno, trance… GiantSteps), when measured. */
  electronic?: { n: number; right: number; near?: number } | null;
}

// ------------------------------------------------------------------ comparison and recipe (docs/api.md §4)

export interface CompareSide {
  id: string;
  filename: string;
  duration_s: number;
  bpm: number | null;
  total_bars: number;
  /** Empty when the analysis has no arrangement. */
  sections: Section[];
  /** One value (0..1) per bar. */
  energy_curve: number[];
}

/** `info` = a fact without judgement (e.g. a different key). */
export type RowStatus = "match" | "close" | "far" | "info";

export interface CompareRow {
  key: string;
  /** "Mezcla", "Dinámica", "Groove", "Armonía", "Arreglo" or "Roles". */
  group: string;
  label: string;
  /** Already formatted by the backend ("−8,0 LUFS"). */
  a: string;
  b: string;
  status: RowStatus;
  advice: string | null;
  confidence: number;
  /** Only against a profile: what the references span. */
  range?: RowRange | null;
}

export interface RowRange {
  /** Already formatted, like `a` and `b`. */
  lo: string;
  hi: string;
  /** Your value inside the range: 0 = lo, 1 = hi. Falls outside 0..1 when your value does. */
  a_pos: number;
}

/** `diff_db` = a − b. Against a profile, `b_lo_db`..`b_hi_db` is the range of the references. */
export interface SpectrumDiff extends Band {
  a_db: number;
  b_db: number;
  diff_db: number;
  b_lo_db?: number | null;
  b_hi_db?: number | null;
}

export interface ReferenceInfo {
  id: string;
  filename: string;
  bpm: number | null;
}

/** `a` is the producer's track, `b` the reference (with a profile, the reference closest to the median). */
export interface Comparison {
  a: CompareSide;
  b: CompareSide;
  /** Every reference; one element when there is a single one. */
  references: ReferenceInfo[];
  /** True with 2+ references: rows and spectrum compare against their median, not against `b`. */
  profile: boolean;
  /** Gains (≤ 0 dB) that bring both tracks to the same loudness. */
  gain_match_db: { a: number; b: number };
  /** 0–5 actions, most important first; `row` is a CompareRow.key. */
  priorities: { text: string; row: string }[];
  rows: CompareRow[];
  spectrum: SpectrumDiff[];
  arrangement: { summary: string[] };
}

export interface RecipeStep {
  group: string;
  title: string;
  detail: string;
  confidence: number;
}

export interface Recipe {
  steps: RecipeStep[];
}

// ------------------------------------------------------------------ notes for the piano roll (docs/api.md §5)

/** Seconds of the original audio, GM pitch, velocity 1..127. */
export type Note = [start_s: number, dur_s: number, pitch: number, velocity: number];

export interface Notes {
  drums: Note[];
  /** Empty when there is no bass transcription. */
  bass: Note[];
}
