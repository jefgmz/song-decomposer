# App contract: HTTP API and new report sections

Shared source of truth for the backend (`src/decomposer/api/`), the Phase 2/3 analyzers and the UI (`web/`).
If you change a shape here, change all three. All new fields are **optional** in the UI:
an old analysis or a skipped analyzer must not break the screen.

## 1. API (FastAPI, prefix `/api`)

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health` | `{version, separator: "demucs"\|"hpss", device: "cuda"\|"mps"\|"cpu", queue: n}`. If the app requires a key and it has not been given yet: only `{locked: true}` |
| GET | `/api/reliability` | `{claims: ReliabilityRow[]}`: how often each kind of data point is right and how that is known (§6) |
| POST | `/api/access` | `{key}` → 204 and the session cookie. 401 if it is not the key, 429 after 8 failed attempts (wait a minute) |
| GET | `/api/jobs` | List of `JobSummary[]`, most recent first |
| POST | `/api/jobs` | `multipart/form-data` with `file` (wav, mp3, aiff, flac, ogg, m4a). Returns `Job` (201). If the same audio already exists (sha256), returns that job (200) |
| GET | `/api/jobs/{id}` | `Job` (status and progress; the UI polls every ~1 s while `status` ∈ queued, running) |
| GET | `/api/jobs/{id}/report` | `SongReport` (JSON, see §2). 404 if it has not finished yet |
| GET | `/api/jobs/{id}/files/{path}` | One artefact: `drums.mid`, `bass.mid`, `stems/drums.mp3`, `peaks.json`, `report.md`, ... |
| GET | `/api/jobs/{id}/bundle.zip` | DAW package: all the MIDI files, stems, `groove.json`, `report.md`, `LEEME.txt` |
| POST | `/api/jobs/{id}/groove-apply` | `multipart`: `file` (.mid) + `amount` (0..1, default 0.8). Returns the MIDI with the groove applied |
| POST | `/api/jobs/{id}/retry` | Re-queues a failed job (or re-analyses a finished one) |
| DELETE | `/api/jobs/{id}` | Deletes the job and its files |

The UI is served as static files from `/` (Vite build in `web/dist`, copied into the package or mounted in Docker).

```ts
type JobStatus = "queued" | "running" | "done" | "error";
interface Job {
  id: string;                 // 12 hex
  filename: string;           // original name
  status: JobStatus;
  stage: string | null;       // human-readable, in the request's language: "Separating stems (Demucs)", "Detecting drums", ...
  progress: number;           // 0..1
  created_at: string;         // ISO 8601
  finished_at: string | null;
  error: string | null;
  duration_s: number | null;
}
interface JobSummary extends Job {
  bpm: number | null; key: string | null; camelot: string | null;
  pattern: string | null;     // readable label of the main pattern
  lufs: number | null;
  // The track shape for the list: 0-100 per column (up to 120) and stem. The height is the energy of those bars and is
  // split by what each stem contributes. null without arrangement or roles.
  shape: Record<"drums" | "bass" | "vocals" | "other", number[]> | null;
}
```

With a key (local network), everything else answers 401 without the cookie.

### Artefacts of each job (`files/...`)

| File | Contents |
|---|---|
| `report.json`, `report.md` | The report (English; Spanish in `report.es.json`, `report.es.md`, see §7) |
| `<track>.als` (ZIP only) | Ableton Live project: stems, MIDI, tempo and locators. Requires a Live template and constant tempo |
| `drums.mid`, `drums_quantized.mid` | Drums with tempo map (existing) |
| `groove_template.mid`, `groove.json` | Groove template (existing) |
| `bass.mid` | Transcribed bassline (new, if there is a bass stem) |
| `stems/{drums,bass,vocals,other}.mp3` | Demucs stems, 192 kbps stereo (they do not exist with HPSS) |
| `stems/mix.mp3` | The original audio re-encoded, for the player |
| `peaks.json` | `{ "sr_peaks": 100, "duration_s": n, "stems": { "mix": number[], "drums": number[], ... } }`: absolute peak 0..1 every 10 ms, to draw the waveform without decoding |

## 2. New sections of the `SongReport`

`groove.instruments[].swing_16` (`Measured<number> | null`, optional): each instrument's own swing.

The existing sections (`tempo`, `key`, `loudness`, `groove`, `patterns`, `pocket`, `voices`, `alignment`) do not
change. `Measured<T>` is `{value: T, confidence: number, unit: string|null, note: string|null}`.
Bars: bar 0 starts at `grid.beats[grid.downbeat_index % grid.beats_per_bar]` (the first
downbeat of the grid, which covers the whole track); bar k starts `k * beats_per_bar` beats later. The UI always positions
itself with `start_s` / `time_s`, never by counting bars. Shared helper: `decomposer.analyzers.bars.bar_starts(grid)`.

### `arrangement` (ArrangementMap, Phase 2)

```ts
type SectionLabel = "intro" | "build" | "drop" | "breakdown" | "outro"     // electronic
                  | "verse" | "prechorus" | "chorus" | "bridge" | "section"; // song / generic
interface Arrangement {
  bars: BarInfo[];                 // one element per bar, in order
  sections: Section[];             // cover every bar with no gaps
  transitions: Transition[];
  phrase_bars: number;             // 4, 8 or 16: the track's typical phrase
  form: string;                    // "intro · build · drop · breakdown · build · drop · outro"
  energy_curve: number[];          // = bars[].energy, for quick plotting
}
interface BarInfo {
  index: number; start_s: number; end_s: number;
  energy: number;                  // 0..1, relative loudness of the mix within the track
  layers: { drums: number; bass: number; vocals: number; other: number }; // 0..1 activity of each stem
  kick: boolean;                   // there is a kick in the bar
}
interface Section {
  index: number; label: SectionLabel; name: string;  // name: "Drop 1", "Breakdown", "Verse 2" ...
  start_bar: number; end_bar: number;                // end exclusive
  start_s: number; end_s: number;
  energy: number;                                     // mean 0..1
  confidence: number;
  layers_in: string[]; layers_out: string[];          // stems that come in / drop out relative to the previous section
  variations?: number[];                              // bars where something changes within the section (a vocal comes in, the hats drop out)
}
type TransitionKind = "kick_out" | "drum_fill" | "riser" | "filter_sweep" | "impact" | "drop" | "stop";
interface Transition { bar: number; time_s: number; kind: TransitionKind; description: string; confidence: number; }
```

### `roles` (RoleMap, Phase 2)

```ts
type Stem = "drums" | "bass" | "vocals" | "other";
interface Roles {
  protagonist: Measured<Stem>;            // who leads the track
  stems: StemRole[];
  by_section: { section_index: number; lead: Stem; ranking: { stem: Stem; share: number }[] }[];
  by_bar: Record<Stem, number[]>;         // share 0..1 per bar (sums to ≈ 1), for a stacked area
  low_end: {
    sub_owner: Measured<"kick" | "bass" | "shared">;  // who owns < 60 Hz
    kick_bass_overlap_db: number;         // how much the bass steps on the kick in its band (negative = clean)
  };
  summary: string[];                      // sentences in the report's language, hedged by confidence
}
interface StemRole {
  stem: Stem; share: number;              // fraction of the track's perceived loudness
  presence: number;                       // fraction of bars where it plays
  character: string;                      // contract values (Spanish ids): "protagonista" (lead), "acompañamiento" (accompaniment), "textura" (texture), "ausente" (absent)
}
```

### `sound` (SoundDNA, Phase 3)

```ts
interface Sound {
  spectral_balance: { bands: { name: string; lo_hz: number; hi_hz: number; db: number }[]; // db relative to the mean
                      tilt_db_per_oct: number; centroid_hz: number };
  stereo: { width: number;                                   // 0 mono .. 1 very wide
            by_band: { name: string; lo_hz: number; hi_hz: number; width: number }[];
            sub_mono: Measured<boolean>; correlation: number };
  sidechain: { detected: Measured<boolean>; depth_db: number | null; release_ms: number | null;
               target: Stem | null;                          // stem that pumps with the kick
               curve: number[] | null };                     // mean gain (dB) at 32 points over a quarter note from the kick
  dynamics: { crest_db: number; punch: number; per_stem: Record<string, { crest_db: number }> };
  attributes: { key: string; label: string; value: string; confidence: number }[]; // labels for chips in the UI
  summary: string[];
}
```

### `bassline` (BassLine, Phase 2/3)

```ts
interface Bassline {
  notes: number;                       // transcribed notes (exported to bass.mid)
  range: [string, string];             // ["A1", "E2"]
  root_histogram: Record<string, number>; // pitch class -> fraction of the time
  movement: Measured<"pedal" | "riff" | "walking" | "melodic">;
  key_support: string | null;          // key suggested by the bass, if it differs from key.key
  summary: string[];
}
```

## 3. By-ear QA: annotations (golden set from the app)

Every claim in the report can be marked as correct, wrong or unsure, with an optional correction. A track's
annotations are exported in the `docs/golden-set.md` format, and the aggregated summary measures accuracy
"according to your ears" per claim type.

| Method | Path | What it does |
|---|---|---|
| GET | `/api/jobs/{id}/annotations` | The track's `Annotations` (empty if there are none) |
| PUT | `/api/jobs/{id}/annotations` | Replaces the whole document (the UI saves with a ~500 ms debounce) |
| GET | `/api/jobs/{id}/golden.yaml` | Annotation in golden-set format (download) |
| GET | `/api/qa/summary` | `QaSummary`: accuracy per claim across all annotated tracks |
| GET | `/api/qa/golden.zip` | All the `golden.yaml` files (one per annotated track) |

```ts
type Verdict = "ok" | "wrong" | "unsure";
interface ClaimReview {
  verdict: Verdict;
  correction?: string | null;   // correct value according to the producer ("A minor", "125", "breakdown", "no")
  note?: string | null;
  claimed?: string | null;      // what the report said when it was annotated (sent by the UI)
}
interface Annotations {
  claims: Record<string, ClaimReview>;  // key = ClaimId (below)
  genre?: string | null;                // "tech house", ...
  free_notes?: string | null;
  analyzers?: Record<string, string>;   // versions of the annotated report (set by the backend)
  updated_at?: string | null;           // set by the backend
  archived?: object[];                  // reviews of values that a re-analysis no longer reports (read-only)
}
interface QaSummary {
  songs: number;                        // tracks with at least one reviewed claim
  reviewed: number;
  by_claim: { claim: string; label: string; ok: number; wrong: number; unsure: number; accuracy: number | null }[];
}
```

`ClaimId` (the part before `:` groups entries in the summary):

| ClaimId | Claim | Expected correction |
|---|---|---|
| `tempo.bpm` | BPM | number |
| `key` | Key | "G# minor" |
| `groove.feel` | Binary/ternary feel | binary \| ternary |
| `groove.swing_16` | Sixteenth-note swing | number (%) |
| `patterns.best` | Main pattern | template key |
| `voices.snare` | What is snare/clap vs percussion | text |
| `pocket.role` | Bass role vs kick | locked_to_kick \| offbeat \| independent |
| `arrangement.section:<index>` | Label and boundaries of a section | label (`drop`, `breakdown`…) or "bar N" |
| `arrangement.transition:<index>` | A detected transition | "does not exist" / correct type |
| `roles.protagonist` | Lead | stem |
| `roles.sub_owner` | Who owns the sub | kick \| bass \| shared |
| `sound.sidechain` | Sidechain detected or not, depth, release | "no" / "yes, −6 dB" |
| `sound.sub_mono` | Mono sub | yes \| no |
| `sound.brightness` | Brightness / balance | text |
| `bassline.movement` | Bass movement | pedal \| riff \| walking \| melodic |
| `bassline.notes` | Notes in `bass.mid` | text |
| `drums.kick` | Kicks in `drums.mid` | text ("kicks missing in drop 2") |

On re-analysis, each review follows its value: a section whose index changed keeps its review, and whatever the
new report no longer says moves to `archived` (it still counts as truth in the golden set). A PUT with `analyzers`
different from those of the current report answers **409**: the tab was left open from before the re-analysis.

A job can end up `done` with an `error`: the re-analysis failed and the previous report is kept.

The API only accepts requests to `localhost`, to an IP or to the names in `DECOMPOSER_ALLOWED_HOSTS`, and rejects (403)
writes that come from another website.

## 4. Comparison against a reference, and recipe

| Method | Path | What it does |
|---|---|---|
| GET | `/api/compare?a={id}&b={id}` | `Comparison`: `a` is your track, `b` the reference. 404 if either does not exist or has not finished, 422 if they are the same |
| GET | `/api/jobs/{id}/recipe` | `Recipe`: steps to recreate the track in the DAW |

```ts
interface Comparison {
  a: CompareSide; b: CompareSide;
  gain_match_db: { a: number; b: number };  // gain (≤ 0) to hear both at the same loudness: turns down the louder one
  priorities: { text: string; row: string }[];   // 0-5 actions, most important first; row = Row.key
  rows: Row[];
  spectrum: { name: string; lo_hz: number; hi_hz: number; a_db: number; b_db: number; diff_db: number }[]; // diff = a - b
  arrangement: { summary: string[] };            // sentences; the sections come in CompareSide
}
interface CompareSide {
  id: string; filename: string; duration_s: number; bpm: number | null;
  total_bars: number;
  sections: Section[];                           // as in arrangement.sections ([] if there are none)
  energy_curve: number[];                        // per bar
}
interface Row {
  key: string; group: "Mezcla" | "Dinámica" | "Groove" | "Armonía" | "Arreglo" | "Roles";
  label: string;
  a: string; b: string;                          // already formatted ("−8.0 LUFS")
  status: "match" | "close" | "far" | "info";    // info = data point without a judgement (e.g. a different key)
  advice: string | null;                         // what to do in YOUR track to get closer
  confidence: number;
}
interface Recipe { steps: { group: string; title: string; detail: string; confidence: number }[] }
```

The `Row.group` literals are the Spanish identifiers the backend emits for the groups Mix, Dynamics, Groove, Harmony,
Arrangement and Roles.

### Multiple references

`GET /api/compare?a={id}&b={id},{id},…` accepts 1 to 20 references (no repeats and not including `a`; otherwise 422). With 2 or more, `b`
is a **profile**: the median of the references, and with 3 or more the judgement uses their real range (if your value falls between the
minimum and the maximum of the references, the row is `match`). Fields added to the response, always present:

```ts
interface Comparison { /* ... */
  references: { id: string; filename: string; bpm: number | null }[];  // 1 if there is only one
  profile: boolean;                        // true with 2+: `b` is the median, not a track
}
interface Row { /* ... */
  range: { lo: string; hi: string; a_pos: number } | null;  // profile: range of the references; a_pos: 0 = lo, 1 = hi (can fall outside)
}
// spectrum[]: with a profile, b_lo_db and b_hi_db are added (number | null)
```

With a profile, `b.id` and `b.filename` are those of the track closest to the median (the one that plays in the A/B and whose arrangement
is shown). `gain_match_db` refers to that track.

## 5. Notes for the piano roll

`GET /api/jobs/{id}/notes` → `Notes`. 404 if the job has not finished. Times in seconds **of the original audio** (the same as the
player's), regardless of whether the tempo is constant.

```ts
interface Notes {
  drums: Note[];      // GM pitch: 36 kick, 38 snare/clap, 42 hats, 63 percussion
  bass: Note[];       // [] if there is none
}
type Note = [start_s: number, dur_s: number, pitch: number, velocity: number];  // velocity 1..127
```

## 6. Reliability

Every `confidence` in the report is the **probability that the data point is correct**, not how much data supports it (finding 34).

`GET /api/reliability` → one row per kind of data point: `claim`, `label`, `meaning`, `basis` (`songs` | `drummers` | `standard` | `rendered` |
`synthetic` | `none`), `basis_text`, `grade` (`alta` | `media` | `baja` | `sin medir`, i.e. high, medium, low, not measured), `right` (hit rate,
0-1), `near` (hits or near misses: double or half tempo, neighbouring key), `n`, `genres`, `levels` (hit rate per confidence level) and
`electronic` (`n`, `right`, `near` measured on electronic music only, GiantSteps; may be missing). The numbers come from `eval reliability --save`.

New report fields: `tempo.metre` (`"4/4"` or `"3/4"` with confidence), `patterns.description` (always), `patterns.steps_per_beat` (3 =
ternary) and `patterns.beats_per_bar`. `patterns.dominant` has `steps_per_beat × beats_per_bar` steps, not always 16. `patterns.best` is null
when no known pattern fits.

## 7. Language

Product text exists in English and Spanish. Every endpoint accepts `?lang=en|es` (or the `X-Lang` header) and answers with every
human-readable text in that language. Without either, the answer is in the server's language (`decomposer --lang`,
`DECOMPOSER_LANG`; English by default), so clients should always send it. Values are parsed loosely (`es`, `es-MX` → Spanish; anything else →
English).

A finished analysis stores the report in both languages: `report.json` and `report.md` (English), `report.es.json` and `report.es.md`
(Spanish). `GET /api/jobs/{id}/report?lang=es` serves `report.es.json`. Analyses made before reports were bilingual have only
`report.json`, which is served for either language.

Some values are identifiers, not text, and stay the same in both languages; clients map them to display words:
compare `group` (`"Mezcla"`, `"Dinámica"`, `"Groove"`, `"Armonía"`, `"Arreglo"`, `"Roles"`), reliability `grade`
(`alta`, `media`, `baja`, `sin medir`), roles `character` (`protagonista`, `acompañamiento`, `textura`, `ausente`) and sound
attribute `key` (`brillo`, `ancho`, `pegada`, `dinamica`). The DAW package names its files per language (`README.txt` /
`LEEME.txt`, `analysis.md` / `analisis.md`).
