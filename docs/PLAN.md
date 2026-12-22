# Song Decomposer: product and architecture plan

> Status (2026-12-16): Phases 0 and 1 complete; first version of Phases 2, 3 and 4 (arrangement, roles, sound aesthetics,
> bass to MIDI, local web app and Docker). Results and open items: `docs/eval-notes.md`.

## 1. Vision

Tools like Moises or Chordify tell you **what** a song contains (BPM, key, chords).
Song Decomposer tells you **how it is made and why it sounds the way it does**, and hands over material to work with:
grid-aligned MIDI, groove templates, stems and recipes to recreate it in Ableton Live and FL Studio.

Audience: first, a producer's personal tool (local, Apple Silicon); later, a SaaS for producers.

## 2. The 4 differentiating pillars

| Pillar | Question | Own analyzers |
|---|---|---|
| **Groove and microtiming** | Quantized or played? Where does each instrument sit? How much swing? | GrooveDNA, PocketMeter, PatternMatcher, DrumVoices, GrooveExport |
| **Roles in the mix** | Who leads each section? Who carries the hook? | RoleMap, StageMap, LowEndInspector, MaskingMap |
| **Arrangement** | What comes in and what drops out? Which transition tricks does it use? | ArrangementMap, EnergyCurve, TransitionDetector, FormStats, VariationTracker |
| **Sound aesthetics** | What kind of sounds and processing is it made with? | SoundDNA, VocalFX, SidechainDetector, SoundRecipe, SampleMatcher |

Product rule: **never guess brands or plugins**. Everything is broken down into measurable attributes, each with its own confidence.

## 3. Accuracy strategy ("as close to reality as possible")

1. **Three sources of truth.** Public datasets (see §5), **synthetic data with known parameters** (`decomposer.eval.synth`) and a **golden set** labelled by ear by the producer.
2. **Eval harness** (`decomposer eval ...`). Every analyzer has metrics and thresholds (`src/decomposer/eval/thresholds.yaml`). A change that makes a metric worse is not merged.
3. **Comparison against an oracle.** Every analyzer runs twice: on the ground truth (real times and grid) and on what was detected. The difference separates detection error from error in the musical formula.
4. **Consistency checks** between analyzers (key ↔ bass, tempo ↔ drums).
5. **Calibrated confidence.** ≥ 0.8 is stated, between 0.5 and 0.8 is phrased as "probably", < 0.5 is not shown in the text.
6. **👍/👎 feedback per claim** in the UI, feeding the dataset (Phase 4+).

## 4. Architecture

```
decomposer-core (Python package, no UI)
 ├── core/       analyzer graph (DAG) + content-addressed cache + Measured[T]
 ├── dsp/        high-precision onset detection
 ├── analyzers/  separation → drums → grid → voices → groove / patterns / pocket, + key, loudness
 ├── exporters/  MIDI with tempo map, groove template, JSON/Markdown reports
 ├── eval/       synthesis with known ground truth, Groove MIDI Dataset, metrics, harness
 └── cli.py      `decomposer analyze | groove-apply | synth | eval | data`
```

- Each analyzer declares `name`, `version`, `requires` and a pydantic `Config`. The cache key is
  `hash(audio) + name + version + config + dependency keys`: if an analyzer changes, only what depends on it is recomputed.
- Backends are interchangeable behind a single contract: separation (`passthrough | hpss | demucs`)
  and drum transcription (`spectral` today; ADTOF/NMF later).
- **Local-first.** The same core runs on the Mac (CPU/MPS) and on cloud workers (CUDA); only the device and the storage change. See ADR-0002.

Decisions are recorded in `docs/adr/`.

## 5. Datasets

| Use | Dataset | Licence | Role |
|---|---|---|---|
| Groove | Groove MIDI Dataset (MIDI) | CC BY 4.0 | Train + evaluate ✅ |
| Groove | E-GMD / StemGMD (audio) | CC BY 4.0 | Evaluate with real timbres (heavy: > 50 GB) |
| Roles | MoisesDB, MUSDB18-HQ, Cambridge-MT | NC / research | Internal evaluation only ⚠️ |
| Roles | Slakh2100 | CC BY 4.0 | Train + evaluate ✅ |
| Arrangement | Harmonix Set, SALAMI, McGill Billboard | Open annotations | ✅ |
| Aesthetics | MTG-Jamendo, FMA, NSynth, VocalSet | CC (varies) | ✅ |
| Synthesis | Lakh MIDI | CC BY 4.0 | Raw material to render with known ground truth ✅ |
| Samples | Freesound (CC0) | CC0 / CC BY | Demo library for SampleMatcher |

Rule: **train only on ✅ + our own synthetic data**. The ⚠️ ones are for internal benchmarking only. Every licence must be verified before a commercial launch.

**Golden set (the producer's task).** 30–50 well-known songs, prioritising tech house (what the producer has most of), plus rock, pop, reggae and urban. Annotation format: `docs/golden-set.md`.

## 6. Genre adapters

The analyzers are general. The genre only switches on priors and templates:

- **Electronic (tech house, house, techno).** Four-on-the-floor, off-beat hats, 52–58% sixteenth-note swing, off-beat bass, sidechain, build-ups and drops. *First genre in the golden set.*
- **Rock.** Live tempo and its drift, push in the choruses, double-tracked guitars.
- **Pop.** Hook timing, vocal layers, energy curve.
- **Reggae.** One drop, rockers and steppers, skank, lead bass, dub effects.
- **Urban.** Dembow 3+3+2, trap (half-time, hi-hat rolls), 808s with glides, autotune.

## 7. Roadmap

| Phase | Status | Deliverable |
|---|---|---|
| **0. Harness + synthesis + GMD** | ✅ | Graph, cache, synthetic generator, GMD loader, metrics, thresholds |
| **1. Core + GrooveDNA** | ✅ (open items in eval-notes) | `decomposer analyze`: tempo/grid, drum onsets, DrumVoices (snare vs percussion), GrooveDNA, PatternMatcher, PocketMeter, key, loudness, MIDI with tempo map, groove template, `groove-apply` |
| 2. RoleMap + ArrangementMap | 🟡 v0.1 | ✅ sections, layer timeline, transitions, roles per section, low end, bass to MIDI. ✅ Ableton project (.als). ⏳ StageMap, MaskingMap, FL package |
| 3. SoundDNA | 🟡 v0.1 | ✅ spectral balance, stereo, mono sub, sidechain, dynamics. ✅ SoundRecipe (recipe). ⏳ VocalFX, SampleMatcher |
| 4. Local UI | ✅ v0.4 | ✅ piano roll with MIDI audition, multiple references, comparison against a reference with loudness-matched A/B, library, arrangement timeline, stem mixer, groove, roles, sound, bass, DAW package aligned to bar 1, groove application, ✓/✗/? QA → golden set and by-ear accuracy (`docs/qa.md`), Docker |
| 5. SaaS | ⏳ | GPU workers, accounts, shared cache, opt-in use of user projects as ground truth |

## 8. Known limitations of Phase 1

- 4/4 and 3/4 time signatures (finding 31). Others (5/4, 7/8) are read as the closest one.
- Drums in 3 classes: kick, snare/clap/rim and hi-hat/cymbals. Toms are ignored.
- Snare ghost notes (~−19 dB) are not detected yet.
- Without Demucs, the drums are isolated with HPSS: the bass attack leaks in as kick. **For full songs use
  `--separator demucs`** (or `auto` with the extra installed).
- Tempo: ~15% of syncopated grooves are read at a 3:2 ratio (GMD). ×2/×½ is reported as an alternative.
- Microtiming offsets are reported **relative to the kick** (ADR-0003). A global "laid-back" feel of the whole band cannot be identified from the audio.
