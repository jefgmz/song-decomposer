# By-ear QA stage

This is the part only a producer can do: listen and say whether the analysis is true. Everything happens inside
the app, and every review is saved as a golden set (`docs/golden-set.md`), so it also serves to measure
future versions.

## Getting started

```bash
make app                    # native (Mac GPU), or:
docker compose up           # Docker
```

Open <http://localhost:8000>. The author's 5 test tracks are already analysed.

## How to review a track

1. Open the track and press **Review by ear** (Revisar a oído). Three buttons appear next to each data point: ✓ correct, ✗ wrong and ? unsure.
2. With ✗, write the correct value (the key, the BPM, the section label, "there is no sidechain"…). With ?, leave
   a note.
3. Use **▶** on each section and transition to listen right there. Mute stems at the bottom, or with M and S on
   each track, to isolate the bass, the drums or the vocals.
4. Mark only what you hear **for sure**. Anything doubtful does not count as truth.
5. The **Your review** (Tu revisión) tab shows how far along you are, what is left and your notes. It saves itself.
6. **Accuracy** (Precisión, at the top) shows the % of correct claims per claim type across all tracks.

## What to review first (what the machine cannot verify on its own)

| Priority | What | Where | Why |
|---|---|---|---|
| 1 | **Bar 1 and sections** | The tracks at the top and the Arrangement (Arreglo) tab | Is the grid's "1" the real 1? Do the drops, breakdowns and build-ups start where it says? In **Second Wind** the 1 moved: it is now the start of the audio. Confirm it |
| 2 | **Key** | Header | The tags say 1A. **Low Tide** comes out as G minor: is the tag wrong or the analysis? |
| 3 | **Sidechain** | Mix (Mezcla) tab | Detected in Paper Moon (bass), Warehouse Lights (synths) and Low Tide (vocals, unsure). Does it really pump? And not in the other two? |
| 4 | **Kicks** | Groove tab: piano roll and **Listen to the MIDI** (Escuchar el MIDI) | Are kicks missing or extra? In **Second Wind** (30–34 s): is what plays on the sixteenth before beat 3 and before beat 1 a kick or the bass? |
| 5 | **Transitions** | Arrangement tab | Risers, filters, kick out, impacts: do they exist? |
| 6 | **Clap vs percussion** | Groove tab | Is the "Snare / clap" group only the clap? |
| 7 | **Bass** | Bass (Bajo) tab: piano roll and **Listen to the MIDI** with the bass stem muted | Do the notes sound like the bass? Is the movement (riff, pedal…) right? |
| 8 | **Lead and sub** | Mix tab | Does the bass lead? Who owns the sub? |
| 9 | **Swing and feel** | Groove tab | Does the stated swing feel like that? |

## Trying the material in the DAW

1. **Download for my DAW** (Descargar para mi DAW) on the track page.
2. New project at the track's BPM. Drag `drums.mid`, `bass.mid` and the `stems/*.flac` to **bar 1**.
3. Or open the package's `.als` directly: it should come with everything in place. Check that everything lines up without moving anything (the stems come with exactly the right silence in front).
4. Ableton: drag `groove_template.mid` into a clip, right-click → *Extract Groove(s)*, and apply it to a pattern of your own.
5. FL Studio: use **Apply groove** (Aplicar groove) in the Downloads (Descargas) tab with a MIDI file of your own.

Note any offset in the QA ("the stems arrive 20 ms late", "bass.mid has extra notes in drop 2").

## Comparing with a reference

In **Compare** (Comparar), pick one of your tracks and one you like. Switch with **X** while they play and jump to the same drop in both.
With 3 or more references, the normal range comes from them and the advice is more reliable. Check whether what "What to change first" (Qué cambiar primero) says matches what you would do: those tolerances are the author's judgement, not a measurement.

## When you are done

- **Accuracy → Download golden set (.zip)**: put the YAML files in `golden/annotations/`.
- `uv run decomposer eval golden` compares the current reports with what you marked. Use it to measure every change.
- That starts the next cycle: what came out wrong gets fixed and is measured against your annotations.

## Already known (no need to report it)

- Snare ghost notes: not detected yet.
- The Demucs stems sometimes leave the bass inside the drums (Second Wind): that track's bass comes out poor.
- In Docker the analysis takes ~5–6 min per track (CPU); native ~1:45.
