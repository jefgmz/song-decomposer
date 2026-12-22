# Evaluation notes: what was measured and why each number is what it is

Engineering log for Phase 0/1 (2026-12-16). Every decision in the drum and grid analyzers
came from a measurement. If you change a threshold, record the new measurement here.

## Current status

```bash
uv run decomposer eval synthetic      # 11/11 scenarios pass
uv run pytest -q                      # 130+ tests (including arrangement, roles, sound, bass, API and QA)
uv run decomposer eval gmd --limit 40 # baseline OK; open targets (below)
uv run decomposer eval reliability    # 210 songs from 10 genres and 150 drummers (~8 min; findings 31-34)
```

| Suite | Metric | Result | Threshold |
|---|---|---|---|
| Synthetic (11 scenarios) | Onset F1 kick/hats | 1.00 | ≥ 0.93 |
| | Snare F1 | 0.94–1.00 (ghost notes aside) | ≥ 0.93 |
| | Timing error (median) | 0.03–0.27 ms | ≤ 0.5 ms |
| | Swing vs oracle | ≤ 0.1 pts | ≤ 1.5 |
| | Offset vs kick vs oracle | ≤ 0.9 ms | ≤ 2 ms |
| | Tempo, downbeat, feel, pattern, bass role | correct | required |
| GMD (40 real drummers) | Onset F1 | 0.87 (kick 0.90, snare 0.89, hats 0.84) | ≥ 0.85 (target 0.93) |
| | Timing error | 0.09 ms | ≤ 0.2 ms |
| | Offset vs kick (snare, hats) | 3.6 ms | ≤ 4.5 ms (target 3.0) |
| | Humanisation | 1.16 ms | ≤ 1.5 ms |
| | Swing 16 | 0.80 pts | ≤ 1.5 |
| | Feel agreement | 97% | ≥ 90% |
| | Tempo: exact level / ×2 / 3:2 | 72% / 12% / 15% | 3:2 ≤ 20% (target 5%) |

## Findings (in the order they came up)

1. **The real frame period.** A 2 ms hop at 44.1 kHz is 88 samples = 1.9955 ms. Converting with exactly 2 ms
   accumulated 68 ms of drift in 30 s. Everything uses `frame_s = hop / sr`.
2. **Synthetic voices without a fade.** A truncated sample ends in a broadband click that is detected as a hit.
   All voices have an 8 ms fade (`synth._fade`).
3. **Claps.** The envelope maximum is the third hand clap (+18 ms). The onset is the **first** crossing
   after the preceding valley (`_first_crossing`).
4. **Fixed bands do not separate kick from snare.** The kick sweep starts at ~170 Hz and the snare body
   sits at ~190 Hz. Per-band leakage heuristics failed in several ways (they deleted real hats,
   kick tails counted as leakage). Replaced by **semi-adaptive NMF** (Dittmar & Gärtner)
   to decide *whose* energy it is.
5. **Timing is NOT measured on the masked signal.** The STFT mask (46 ms window) produces pre-echo:
   kicks duplicated 15 ms early. The NMF only filters candidates; timing comes from the original stem.
6. **Steep zero-phase filters pre-ring.** An 8th-order band-pass at 30–130 Hz created false onsets
   37–51 ms before every kick. Detection filters are kept at 4th order.
7. **Gates chosen with labelled features** (ad hoc scripts over `eval.synth`; still to be turned into `decomposer eval features`):
   - Kick: band level separates true hits (≈0 dB from typical) from leakage (≈−14 dB). NMF activation is
     the *worst* discriminator for the kick, because with a simultaneous clap the NMF splits the energy. Gate −9 dB,
     plus aggregate energy below 90 Hz (true ≈0, snare/tom leakage ≈−12 dB, gate −8 dB).
   - Snare/hats: NMF activation separates them (true ≥ −8 dB, leakage ≤ −12 dB). Gates −12 / −10.5 dB.
   - **Snare ghost notes (~−19 dB) fall inside the leakage band**: known limitation (see below).
8. **Two-stage refinement.** A hat 20 ms before a laid-back snare captured the snare onset in the
   broadband. Now the *detection* band gives the anchor and the broadband only refines ±8 ms around it.
9. **Grid as a joint model.** A PLL absorbed the snare's lag on 2 and 4. The grid is a robust fit
   `t = b(k) + δ_instrument`, with δ_kick = 0 (ADR-0003). `b(k)` is linear or a cubic spline, with a penalty on
   period change between beats (not on coefficient curvature: with repeated knots at the edges that
   penalises even a constant tempo and the grid collapses).
10. **Initial phase by windowed counting**, not by circular mean: syncopated trap kicks pulled it off by 90 ms.
11. **"Constant tempo" = accumulated drift < 60 ms.** A drummer with a click comes back to the click: 16–56 ms in GMD.
    A ramp accumulates: 2 BPM over 32 bars ≈ 62 ms, 4 BPM ≈ 174 ms. Per-bar tempo variation
    (%) does not separate these cases (humans reach 2.3% and the ramp gives 2.4%).
12. **Placement without swing** and **reference = kick on the beat.** Averaging the kick over all its positions made
    the result depend on the estimated swing (hip hop with kicks on swung sixteenths).
13. **Two oracles in GMD.** The studio metronome is not observable from the audio. The threshold is applied against
    the grid fitted on the *true* hits. The error against the metronome is reported separately (4.1 ms).
14. **Tried and reverted: a T / 2T/3 / 3T/2 metrical-level selector** using templates + subdivision fit.
    It worsened the 3:2 error from 12.5% to 25% in GMD. See "open items".
15. **Full mix with HPSS**: the attack of an off-beat bass goes into the drum stem and is counted as a
    kick (132 vs 64). **With Demucs (htdemucs, MPS) the same mix gives kick 64/64, hats 64/64 and "off-beat
    bass"**, which is correct. 92 s of audio are separated in 17 s on an M1.

16. **First real track (commercial tech house): every kick arrived 30 ms late.** A modern kick is layered:
    a top/click (600 → 170 Hz sweep) and a sub that comes in at 30–130 Hz ~30 ms later. The detector anchored on the
    sub put the off-beat hat "35 ms ahead" and the feel came out ternary with 77% swing. Measured by averaging
    per-band envelopes around 42 kicks: the click is at −32 ms in 600 Hz–16 kHz. Fix: a third
    stage `attack_before` (searches up to 40 ms back in 1–5 kHz for the attack that rises ≥ 10 dB and exceeds the gate). With
    a 200 Hz lower edge the zero-phase filter pre-rings one period (5 ms) and moved classic kicks
    5.5 ms early; with 1 kHz it does not. Without a noise floor, pre-echo out of silence counted as a rise; the `db` is
    clipped 20 dB below the gate. New scenario `tech_house_layered_kick` (voice `kick_layered`): before, 24.9 ms
    of bias, now 0.5. GMD: offset 4.05 → 3.45 ms, swing 1.05 → 0.85, F1 unchanged. Bonus: one drop and reggae
    lowered their timing error (the attack of the classic kick is refined too).
17. **"Breathing tempo" in a track made in a DAW.** In the breaks without a kick the spline follows only the percussion
    and bends: 120 ms of "drift" in a track at exactly 124.00 BPM. Drift is now measured only on beats with a
    kick (if there are ≥ 32); it stays at 1.0 ms.
18. **Cache bug**: `Measured[float]` could not be pickled (the parameterised generic class has no importable
    name). The tests ran with `use_cache=False` and did not catch it. `Measured.__reduce__` rebuilds
    on the base class; there is a round-trip test through the cache.

19. **Snare vs percussion (`DrumVoices`).** In tech house the "snare" class lumped together clap, congas, rims, shakers and
    stabs: 2,000–2,900 hits per track and hundreds of "ghost notes". What it took, in order:
    - **Detecting the percussion.** The NMF threw away the congas (their energy goes to the free components). A
      rejected candidate from the snare band is percussion if it does not fall within ±15 ms of a kick (all kick leakage
      does, no conga does) and is loud in the band (≥ typical − 12 dB; congas −3.6, noise −14 to −30,
      ghost notes −19, which are left out on purpose).
    - **Fixed physical units** for timbre (6 dB per unit, 0.1 of flatness), not scaled by the data:
      a very different voice (a conga 50 dB down above 600 Hz) squashed clap and rim onto the same scale.
    - **Full timbre tree**, not just the snare branch: with a single level the clap stayed stuck to a
      16th-note loop of similar timbre inside a "perc" group (Paper Moon, Low Tide).
    - **The role is decided by the full pattern**: the snare is the leaf that, playing the snare part together with the track's kick
      and hats, best builds a template (`rhythm.score_template`, the same one the matcher uses). Tried and
      discarded: *coverage* of the snare steps (a 16th-note shaker also covers the steps
      of the dembow: Second Wind came out as dembow) and *contrast* (a perc on 1 and 3 looks like a half-time snare
      even if the kick is four-on-the-floor: Low Tide).
    - Similar leaves are merged into the snare only if they do not lower the fit (ghost notes yes, a loop no). For the
      report, percussion is grouped more loosely (`perc_merge_z` 2.5) because it does not decide any role.
    - Humanisation and swing use the kit (kick, snare, hats) first; percussion has looser detection.
      In GMD the toms are "perc" and `perc_vs_kick` (14.5 ms, fills) is reported separately, it does not enter the gate.
    Result: new scenario `tech_house_perc` (clap + congas + rims): snare F1 0.65 → 1.00, perc 0.98.
    The other 9 scenarios do not change (nothing that should not be split is split). GMD: snare F1 unchanged (0.889), swing
    0.85 → 0.80, offset 3.45 → 3.57 ms (the tree sends some rimshots or soft hits to perc).
    New documented limitation: the click of the layered kick falls right on the hats gate (override in
    `tech_house_perc`, hats F1 0.85).
20. **Kick vs bass: bass notes inside the drum stem** (`dsp/lowend.py`, drums 0.6.1, voices 0.7.0).
    Demucs leaves whole bass notes in `drums`. In Second Wind, 227 "kicks" fell on 16ths 7 and 15
    (the note before beat 3 and before beat 1 of a rolling bass) and 28 on the "&". They passed every level and sub gate.
    - **The signature is the pitch**: a kick drops in pitch (Second Wind 84→52 Hz, Warehouse Lights 158→50 Hz, Paper
      Moon 212→53 Hz in 150 ms); a bass note sustains it (86→80 Hz). `sweep` = f0 at 0–40 ms / f0 at
      60–160 ms: real kicks p10 ≥ 1.16, bass 1.03–1.09. Level is no use: with sidechain the bass *grows*
      after the kick, and tech house kicks have long tails.
    - It is bass only if the pitch is **flat** (0.9–1.12) **and** sustains (> −6 dB at 60–160 ms). A `sweep`
      < 0.9 (the pitch "rises") is another hit in the late window: in GMD, which has no bass, a rule of only
      `sweep < 1.2` flagged toms and stacked kicks. Without a clear pitch there is no evidence and it stays a kick.
    - The late window ends before the next low onset (otherwise a note on 16th 7 is measured over
      the kick on beat 3), ignoring re-triggers within the same note: two overlapping bass notes beat and
      re-trigger the detector at 30–80 ms. Candidates with no pitch drop that follow a bass note by
      less than 80 ms are part of it.
    - **Snare gate with mostly junk**: the bass adds hundreds of mid-band candidates with
      NMF activation ~−100 dB. The median of the strong half, and with it the gate, dropped ~60 dB (from −14 to −72 in
      the synthetic test). Now the "typical" activation ignores anything > 60 dB below the p99 (with 40 dB
      soft snares were lost in GMD jazz and blues). The kick level gates do not change: there the −200
      dB of "added nothing" is information (with the cut-off ~120 kicks were lost in Low Tide and Paper Moon).
      Effect on real tracks: Low Tide, snare off 2 and 4: 350 → 92; Rooftop Heat, the hats stop
      reading the kick's click on 1-2-3-4.
    - Percussion excludes candidates on bass notes, just as on kicks.
    - **DrumVoices fragile on Low Tide**: Demucs is not deterministic (the `auto` and `demucs` runs give
      stems that differ by ~1e-4), and with the other stem the clap stayed stuck to a loop in a depth-3 leaf,
      and a group on 1 and 3 won the role (*steppers* template: snare on 3 over a quarter-note kick). Splitting
      everything deeper breaks the clap into velocity layers and the same error appears in Second Wind and in Paper
      Moon. Solution: beyond depth 3 a leaf is split only if a child fills the snare role
      better than the best group (`role_refine_levels`). Result: snare on 2 and 4 in the 5 tracks with both
      stems.
    Result: new scenario `tech_house_bass_bleed` (rolling bass on 2, 6, 7, 10, 14, 15 filtered at −6 dB
    into the drum stem): kick F1 0.53 → 1.00, snare 0.40 → 0.98, bass role `locked_to_kick` → `offbeat`.
    The synthetic bass now has a 25 ms release (with 8 ms the note-off sounded like a hit). The other 10
    scenarios do not change. GMD: snare, hats, offset (3.57 ms), humanisation and swing unchanged; kick
    0.901 → 0.896 (16 real kicks in 40 files read as bass: a tom or a kick on top in the late
    window with flat pitch). Tracks: Second Wind loses 142 false kicks; the rest, 0–26.

21. **ArrangementMap and RoleMap (Phase 2)** (`analyzers/arrangement.py`, `analyzers/roles.py`, 0.1.0). The arrangement is read
    per bar over the Demucs stems: K-weighted loudness of each stem and of the mix, density of kick/hats/snare/percussion
    (voices), brightness and flatness of the "other" stem (filter sweeps and risers) and level of the first beat (impacts). The kick per
    bar is confirmed with the 40–130 Hz band of the drum stem: the false kicks left by the filtered bass in the
    breakdowns (finding 20) produced phantom "kick outs". Sections come from dynamic programming (variance within
    the section + a per-section penalty + a cost for cutting outside the 8/16-bar phrase). Club labels:
    drop = kick + bass + energy near the maximum; the final sections with kick and bass that have lost the upper layers
    are the DJ outro. Synthetic (`eval/synth_structure.py`: 4 tech house forms at 122–128 BPM and a pop track with vocals):
    boundary error 0 bars, labels 100%. On the 5 real tracks the forms are plausible: intros of 16–32
    bars, breakdowns of 16–40, build-ups of 4–8 with a riser or filter, phrases of 8 or 16. RoleMap splits the perceived
    loudness per bar; the drums take 63–86%, so the lead is chosen outside the rhythm section: the bass
    in all 5 tracks (11–30%, confidence 0.85–0.95), with vocals or "other" leading the breakdowns. Limits: it sometimes splits a
    section into "(part 2)" when something changes inside it; a long fade can put a boundary in the middle. **To be verified
    by ear**: the risers, filter sweeps and impacts, and whether the first kick + bass after the intro is a "drop" or a "groove".
22. **SoundDNA and BassLine (Phase 3)** (`analyzers/sound.py`, `analyzers/bassline.py`, 0.1.0). **Sidechain:** the gain of
    each stem (bass, other, vocals) is measured in phase with the kicks, only on kicks where the stem is already sounding steadily before the
    hit (not a note that is dying away, which is what an off-beat bass does) and with no note of its own within ±30–40 ms. The median
    curve is fitted with an exponential recovery model; the release is the time to 90%. It is detected if the fit
    has R² ≥ 0.5, the dip starts at the kick, the depth is ≤ −2 dB and the contrast with the same dip half a beat
    later is ≥ 2 dB (rules out tremolos and gates). Synthetic (`eval/synth_sound.py`): −8 dB/120 ms → −8.5/110; −4/200 →
    −4.25/160; −12/60 → −12.25/60; off-beat bass without ducking → not detected. Tracks: pumping in Paper Moon (bass,
    −4.5 dB, 340 ms, 0.71) and Warehouse Lights (pads, −7 dB, 150 ms, 0.58); Second Wind and Rooftop Heat "probably without
    marked sidechain". Real recall is unknown (in Warehouse Lights 301 of 337 kicks have kick bleed in the bass
    stem): it goes to the golden set. Mono sub in all 5 (bass correlation at 120 Hz ≥ 0.92); balance "balanced" in all 5.
    **BassLine:** bass onsets and YIN at 5.5 kHz (30–400 Hz, ~5 s per track), notes per onset, an 18 dB drop or a stable
    pitch change, discarding "notes" with a kick-like pitch drop. Synthetic: note F1 1.0 (±30 ms, exact pitch)
    on riff, walking and pedal. **Key:** against the "1A" tag (G# minor), the global detector gets 2/5 right; with
    the bass's `key_support`, 4/5 (Paper Moon G# major → G# minor, Rooftop Heat A major → G# minor). Low Tide: the bass
    is on G 66% of the time (tuning −1 cent): either the tag is wrong or there is something we are not seeing. Second Wind: the bass
    stem covers only 14% of the time (Demucs leaves the bass in `drums`) and is not reported. Five tracks is a weak test.
23. **Local app + Docker** (ADR-0004). A 6-min track through the app: 1:40–1:50 native on the M1 (Demucs on MPS ~50 s, the
    rest ~50 s including the MP3s), 5:42 in Docker (CPU). All 5 tracks went through the API without errors.

24. **Bar 1 from the structure, key from the bass, one section per part** (grid 0.4.0, arrangement 0.2.0).
    - **Downbeat**: in four-on-the-floor with a clap on 2 and 4, a grid shifted by two beats plays the same pattern; the
      template ties and the tie-break was random. In 3 of 5 tracks (Low Tide, Paper Moon, Warehouse Lights) the grid's "1"
      was on beat 3: the beat-to-beat energy jumps (drops, breakdowns, the first beat of the track)
      all fell in phase 2 (Warehouse Lights: 11 of 16 jumps > 6 dB). New term in `choose_downbeat`: the mass of
      jumps > 6 dB in each phase, with weight 1.5 against the template's 8, so it only breaks ties (it never contradicts
      a clear pattern). Result: the downbeat lands at ~0.00 s (the start of the audio) in 4 of 5, the clap stays on 2 and
      4, and sections start at bars 1, 25, 33, 49, 65, 97… (multiples of 8). GMD: offset vs kick
      3.565 → 3.445 ms, the rest unchanged; synthetic 11/11. Second Wind is still ambiguous (confidence 0.02, the jumps
      fall in a different phase that the template rejects): **to be verified by ear** where the 1 is. The synthetic test
      (`test_downbeat_structure.py`) also passes without the term: it is a regression test, not proof; the evidence is the tracks.
    - **Key**: if the harmonic detector has confidence < 0.5 and the bass suggests another key (`key_support`), the
      bass's key is reported with the note "according to the bass". Against the 1A tag: 2/5 → 4/5 (Low Tide stays at G minor).
    - **Sections**: consecutive sections with the same label are merged ("Drop 2" + "Drop 2 (part 2)" → "Drop 2"
      with `variations`). Sections per track: 9–14 → 6–12.
    - **DAW package**: bar 1 of every MIDI file is the bar that contains the start of the audio (60 ms
      tolerance) and the package's stems are FLAC with exactly the right silence in front: dragging everything to bar 1 leaves it
      aligned. A round trip through MP3 with libsndfile preserves alignment (0.4 ms), but other decoders do not
      always compensate for the encoder delay; hence FLAC.
    - **Cache**: a track is ~500 MB of stems in the cache. The cache now evicts the least recently used entries once it exceeds
      `DECOMPOSER_CACHE_GB` (3 GB by default).

25. **Independent code review** (2026-12-18). 12 confirmed bugs, fixed and covered by tests in
    `tests/test_review_fixes.py` and `tests/test_api.py`. The ones that change results:
    - **Key** (key 0.2.0): `chroma_stft` normalises every frame, so a silence with a reverb tail weighed more than
      a drop (32 s of C major + 40 s at −60 dB gave F# major). Now energy is the weight. Against the 1A tag, the detector alone
      goes from 2/5 to 3/5; with the bass it stays at 4/5.
    - **Reproducible separation** (separation 0.1.1): Demucs shifts the input randomly. With the randomness seeded, the same
      file always gives the same report.
    - **A single bar 1** (`Grid.bar_one`) for the report, the UI, the MIDI files and the stems. Before, they differed by a bar if
      the audio started mid-bar.
    - **Stems**: a single gain for all of them; before, each one was turned down on its own and they no longer summed to the mix.
    - **Apply groove**: interpolates between steps (rolls and triplets are no longer squashed) and does not cut legato notes.
    - **Memory**: each analysis runs in its own process. The idle app goes from ~4 GB to ~90 MB after three tracks.
26. **Beat This! as a second opinion** (`analyzers/beats.py`, grid 0.5.0). Neural network from JKU Linz (ISMIR 2024, MIT, 8 MB).
    On its own it does not beat our grid (GMD 40: 25 exact tempos vs 29), so it decides only two things:
    - **Tempo at a 3:2 or 4:3 ratio.** GMD 40: wrong level 15% → 5%. In 104 runs not used to design the
      rule: 17% → 11% (fixes 9, breaks 2). Caveat: its authors may have trained on GMD, so the real number may be
      lower. Feel agreement drops from 97% to 90% (2 gain, 2 lose and 2 more files come in): it is at the edge of the gate.
    - **The 1**, if at least 60% of 32 or more downbeats agree. In the 4 tracks the structure already resolved (finding
      24) both models agree with it. In **Second Wind** it moved the 1 to the start of the audio: the clap goes from being
      spread out (208 of 376 on 2 and 4) to landing on 2 and 4 (172 of 182). The messy clap was a symptom of the grid.
    - The minimum of 32 exists because on a 30 s loop it guesses with confidence (16 of 19 downbeats on beat 3).
27. **Ableton project** (`exporters/ableton.py`). Verified by opening it in Live 11.3.22: 7 tracks with their clips, 124
    BPM, 12 named locators and all 5 stems found. It starts from the template of the installed Live (it is not redistributed) and
    a copy is saved in `data/` so that Docker can use it too. Constant tempo only. **To be verified**: Live 12.
28. **Compare and recipe** (`insights/`). Rules over the report, without measuring anything new. The tolerances are mixing
    judgement, not measurement: they have to be tuned with QA.

29. **Per-instrument swing** (groove 0.5.0). Synthetic with swing 54: reads 53.7 on the percussion. Paper Moon: hats 53.8% and percussion
    59.8%, both with confidence 0.76. In the other four tracks hats and percussion differ by less than 3 points.
30. **Multi-reference profile**. With 3 or more, a value within the range of the references generates no advice: Rooftop Heat
    against the other four tracks gives 1 piece of advice. Replaces the judgement-based tolerances of finding 28 where there is data.

31. **Outside tech house the beat tracking failed** (grid 0.6.1). First measurement on real music from other sources: GTZAN, 1,000 30-s excerpts from
    10 genres with annotated beats, time signature and key (`eval/gtzan.py`; even numbers are for design, odd numbers only for
    measurement). The grid came from the autocorrelation of the hits, which only works where the drums mark the beat.

    | 100 excerpts (baseline) → 210 held out (final) | Before | Now |
    |---|---|---|
    | Exact tempo | 67% | 81% |
    | Exact, double or half tempo | 82% | 93% |
    | Beats placed correctly (F1, ±70 ms) | 0.53 | 0.85 |
    | The 1 placed correctly (F1) | 0.29 | 0.71 |
    | Time signature (4/4 or 3/4) | always 4/4 | 93% |

    - **Beat This! carries the beat** and the hits set the exact timing (before, it only broke ties, finding 26). It was not trained on GTZAN.
    - **The tempo is chosen among candidates** (the neural one, the one from the hits, their doubles, halves and 3:2 and 4:3 ratios) with a logit of 8
      signals. The probability of the chosen one is the confidence.
    - **The 1 and the time signature** come from another logit over 7 candidates (4 phases of 4/4 and 3 of 3/4). The drum templates only count if
      they fit almost perfectly: in real music a loose match says nothing.
    - On one of the author's tracks the network marks the beat 40 ms late: before fitting, it is aligned with where most of the kicks land, counting
      hits and not strength (96 very loud kicks from one layer were outweighing 534 normal ones).
    - A tempo within 10 ms of an integer at the end of the track is that integer.
    - The author's 5 tracks give the same tempo and the same 1 as before, now with confidence 0.97 and 0.76-0.98.
    - Trap at 140 BPM is counted at 70, as people annotate it; the report offers the other one.
    - GMD (gate of 40): position against the kick 3.6 → 2.9 ms, humanisation 1.16 → 1.09 ms, swing 0.8 → 0.7, feel 90% → 100%. The judge
      changed: the oracle now knows where the metronome is; before, it was fitted on its own and sometimes landed on the off-beat.
32. **A pattern name that does not fit is worse than none** (patterns 0.3.1). The closest template was always named: dembow came out
    in country and breakbeat in classical. Main cause: in real records the kick and hats leave false snare hits on almost every eighth note,
    10-15 dB below the backbeat. Now each hit is weighted by its strength (`rhythm.hit_accents`) and the 2 and 4 show up. A name is given only if the
    fit is ≥ 0.62 (≥ 0.78 for dense templates); otherwise, a description that works for any rhythm ("Kick on 1 and 3, snare or clap on
    2 and 4"). New: boom bap, drum and bass, bossa, samba, cumbia, half-time trap, waltz, shuffle and swing.
33. **Key learned from real music** (key 0.3.1). The Krumhansl profiles gave 39-45% exact on GTZAN and their confidence was worthless:
    at ≥ 0.8 they were right 49% of the time. A linear model shared by all 12 tonics (`eval fit-key`, 188 excerpts) gives 61% exact and 67% MIREX-weighted
    on 173 held-out excerpts. The bass no longer corrects the key: the model listens to it, and where they disagreed correcting lost as much as it
    won. Letting it only break ties with the second option won 6 to 3 on the design half and lost 3 to 5 on the held-out half: discarded. It stays
    as an alternative. On the author's 5 tracks it matches the tag in 3 (before, 4); in the other two (Rooftop Heat 31%, Low Tide 33%) it says it is
    unsure and the tag is the first alternative.
34. **Confidence is a probability.** Before, it counted hits; now it is fitted against hit rates. On held-out songs, when it says ≥ 90%
    it is right 94% of the time on tempo, 89% on the 1 and 92% on key; below 50% it is right 37%, 18% and 43%. Swing and position confidence come from
    their spread (`measure.within`). `eval reliability --save` measures everything and writes `insights/reliability.json`, which the app shows.
    Limits: GTZAN has 30-s excerpts from before 2002, with no reggaeton, tech house or current urban music; arrangement, roles, sidechain and
    bass are still checked only with fabricated audio, and the app says so.

35. **More datasets, each for what it is really good for** (`eval/datasets.py`, `decomposer data fetch <name>`, with size and hash
    pinned):
    - **GiantSteps+ Key** (600 two-minute Beatport previews; 477 with a single clear key according to experts; CC BY-SA). Electronic:
      79 tech house, 70 deep house, 11 minimal. Beat This! never saw it: it serves to measure tempo (against the Beatport BPM) and key.
      Only the first minute is separated. A handful of corrupted MP3s hung the decoder: each file is decoded in its own process
      with a time limit. After many separations in a row the Mac's GPU degrades (from 10 s to minutes per track): the
      process is restarted every 20.
    - **Ballroom** (698 30-s excerpts of dances: cha-cha, samba, rumba, jive, tango, waltz). **Beat This! was trained on it**, as
      on GMD: the tempo and the 1 from those two datasets measure nothing. It serves for 3/4 time and Latin patterns.
    - **BabySlakh** (20 tracks rendered from MIDI; CC BY 4.0): the exact bass notes. Its basses sound an octave below the
      MIDI (measured: a MIDI C3 sounds at 65 Hz). First bass number: with the isolated stem, note F1 (onset ±50 ms and pitch) 0.38.
      The onset detector fired on the ripple of a sustained note and each trigger split the note into ~80 ms pieces (3-4 times
      more notes than the real ones). Now a note of the same pitch is only split if the level rises ≥ 6 dB (bassline 0.2.0): F1 0.65. The
      synthetic bass tests still give 1.0. Along the real path (mix → Demucs → bass), on the 10 tracks of the `test` half: F1
      0.44, vs 0.60 with the clean stem of those same tracks. Separation costs about 16 points; it is what bass to MIDI lacks
      most, and it is declared as low reliability.
    - **Dances (200 excerpts, 20 per dance).** Time signature: the eight 4/4 dances come out 4/4 100% of the time; Viennese waltz 3/4 100% and
      slow waltz 80%. Since Beat This! saw these tracks in training, the number is optimistic. Patterns: in 3 out of 4 dances
      none is named and the rhythm is described in words, which is correct for rhythms without a template. The names that do come out: waltz for
      waltz (9), shuffle and backbeat for jive (17 of 22), and one clear error: 5 sambas and 2 quicksteps come out as "dembow". Left for the
      next cycle (the samba template exists but scores below dembow on 30-s excerpts).
    - **Key in electronic music.** The model that had only seen GTZAN gets the exact key on 59.5% of the 220 held-out
      GiantSteps tracks (MIREX 0.68), and its confidence was useless there: when it said ≥ 90% it was right 3 out of 7. Refitted with the
      `dev` halves of both datasets (445 excerpts; KeyAnalyzer 0.3.2): electronic 71.8% (MIREX 0.79), GTZAN 61.8% (before
      61.3%). By style, on the `test` half: deep house 85% (27), progressive 79% (24), tech house 62% (26), techno 60% (10). Now,
      when it says 70-90% it is right 95% of the time (76 tracks); when it says ≥ 90%, 93% (28).
    - **The author's 5 tracks with the new model** (all tagged 1A, A♭ minor): 3 of 5 come out G# minor (Second Wind, Paper Moon,
      Warehouse Lights; the last one at 90%). Low Tide comes out G minor (48%) and Rooftop Heat A minor (27%); in both, G# minor is the
      first alternative. As before, 3 of 5, and it flags both misses with low confidence. Tempo 124-126 and 4/4 in all five.
    - **Tempo in electronic music.** With the full analysis, on 189 held-out tracks with a Beatport BPM: 88% exact and 95% exact or octave
      (mean stated confidence 0.91). Tech house 96%, house, deep house and techno 100%, trance 93%. The failure is drum and bass (20%):
      Beatport writes 174 and our selector, tuned to how people count in GTZAN, says 87. A "fast and steady" signal was tried,
      along with refitting on electronic music: +1 track in electronic and −5 points in GMD. Not adopted; 174 remains the tempo alternative the
      report already shows.

36. **Bass through separation, and dembow vs samba.**
    - **The sound's latency is not a transcription error.** The bass notes arrived about 30 ms late against the MIDI, also
      with the clean stem. It depends on the Slakh instrument: the Rickenbacker basses sound 40 ms after their note (quartiles 39-41 ms, very
      narrow); the classic bass and the jay bass, 5 ms. It is the start of the sample, not the detector. The evaluation now removes from each track its
      most common lag (`eval.reliability.render_lag`) before judging onsets at ±50 ms. With that, the real path (mix → Demucs →
      notes) gives F1 0.51 on the `test` half (0.44 without removing it) and the clean stem 0.74 on the 20 tracks.
    - **Where the rest is lost** (`dev` half): missed notes (2,300 of 5,000) and extra notes (1,200). One track loses almost
      everything because Demucs puts its bass in `other` (the bass stem ends up 13 times quieter than `other`): that is not fixable in
      transcription. A fast jazz double bass also fails when clean (0.38). And in two tracks the separated bass comes out an octave low:
      on notes that coincide with a kick, the frames are noisy and YIN takes double the period.
    - **Three pitch fixes** (bassline 0.3.0): without a valley below the threshold, YIN takes the first valley almost as deep as the
      deepest; if there is also a clear valley at half the period (< 0.45), the note is that octave; and each note's pitch comes from its
      most periodic frames. `dev` 0.59 → 0.61, `test` 0.508 → 0.513, clean stem 0.738 → 0.735. Small, but in the same direction;
      the synthetic bass tests still pass.
    - **Dembow in sambas.** Samba and dembow share the tresillo, and the ballroom sambas scored dembow at 0.68-0.73; a rendered dembow
      scores 0.98 and no non-dembow scenario goes above 0.38. Dembow is now named only from 0.75 (patterns
      0.3.2); below that it is described in words. A real recorded dembow is still needed to set that threshold with data.
      Result: the 7 sambas and quicksteps that came out as "dembow" are now described. On the drummers (GMD) 45 patterns are named instead
      of 47, with 77.8% accuracy (before, 78.7%: the two that dropped out were dembows that the MIDI also called dembow).

## First real tracks (5 tech house tracks, `songs/`, Demucs)

| Track | BPM | Feel / swing 16 | Key (tag "1A") | Pattern (conf.) |
|---|---|---|---|---|
| Low Tide | 125.00 constant | binary, 50% | G minor (0.6) ✗ | four-on-the-floor (0.42) |
| Second Wind | 126.00 constant | binary, 54% | G# minor (1.0) ✓ | four-on-the-floor (0.29) |
| Paper Moon | 126.00 constant | binary, 54% (percussion ~60%) | G# major (0.07) ~ | four-on-the-floor (0.50) |
| Rooftop Heat | 125.00 constant | binary, 54% | A major (0.28) ✗ | four-on-the-floor (0.60) |
| Warehouse Lights | 124.00 constant | binary, 48% | G# minor (0.34) ✓ | four-on-the-floor (0.62) |

After finding 20. Bass role: "independent" in all five (25–37% of the notes on the "&").

Separation ~50 s per 5–6-min track on the M1; the rest of the analysis ~20 s. Problems seen and not resolved:

- ~~Bass inside the drum stem~~ → largely resolved by pitch (finding 20): Second Wind loses 142
  false kicks. 114 remain on its 16ths 7 and 15: 70 with no measurable pitch (no evidence, they stay kicks), 31 with a
  pitch drop (they may be real pickup kicks, common in Latin tech house) and 10 on the edge. **To be
  verified by ear** (below).
- ~~"Snare" class = clap + all the percussion~~ → resolved with `DrumVoices` (finding 19). Snare per track:
  383–810 hits, on 2 and 4 in all five. Ghost notes: 827 → 102 (Low Tide, includes a soft clap on the "a" of
  2), 219 → 35, the rest 0–2. Four-on-the-floor template fit: 0.46–0.62 → 0.57–0.81.
- **Pattern confidence** went up (0.24–0.44 → 0.31–0.62) but is still at "probably": the kick does not show up
  on every 2 and 4 (`▓▓` in the dominant pattern), probably the kick gate under the clap.
- **Per-instrument swing**: Paper Moon has hats at 54% and percussion at ~60% (+23 ms on the even 16ths).
  The report gives the kit's; the percussion's is visible in its row. Per-voice swing still needs to be reported.
- **Key**: 2 of 5 a semitone away from the tag (tuning ≈ 0 cents, that is not it). The global key finder (KK
  profiles on STFT chroma) is weak on minimal, bass-dominated tracks. We don't know whether the tag is correct: the
  golden set decides.

## Open items (Phase 1.5)

- **Verify by ear, Second Wind, bars 16–19 counting from 1 (30.9 s, 31.8 s, 32.8 s, 33.7 s)**: is there a kick on the 16th
  before beat 3 and before beat 1, or is it the bass? This decides whether the 114 remaining hits are pickup kicks or bass, and with that
  whether a learned classifier is needed.

- ~~3:2 tempo error~~ → findings 26 and 31. Original text: **3:2 tempo error (15% in GMD)**: funk, soul, Afro-Cuban and breakbeat, where autocorrelation picks the dotted
  quarter note. The idea to try is a backbeat prior (snare on 2 and 4) in the tempo salience, not full
  templates.
- **Offset vs kick 4.0 → 3.0 ms**: the error is concentrated in styles with heavy swing and syncopated kicks.
- **Ghost notes**: a learned candidate classifier is needed (features: band level, activation,
  aggregate energy, rhythmic context) or the ADTOF backend.
- **Real timbres**: GMD uses synthetic timbres. `timing_bias_ms` needs calibrating with E-GMD (real audio, 90 GB)
  on a machine with enough disk space, or with a subset.
- **Tech house golden set** (`docs/golden-set.md`): first validation with the author's own real music.
