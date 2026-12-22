# Interface design

**The app is neutral; the colour belongs to the music.** The only vivid colours are the four stems, always the same ones. Everything
else is slate and paper, so that a colour on screen always means the same thing.

| What | How |
|---|---|
| Stems | Drums `#e67339`, bass `#0486d3`, vocals `#db4da7`, synths and FX `#3fb27e`. They pass colour-blind separation and 3:1 contrast on `--panel` |
| Drum pieces | Shades of the drums orange, always with their name next to them |
| Sections | Lightness, not colour: a drop is light, a breakdown is dark. Hatching = low confidence |
| Actions, focus and cursor | Paper (`--accent`) |
| Confidence | "87 % sure" ("87 % seguro") on the main data points, three grey dots everywhere else. Green and red only for the ✓ and ✗ of the producer's review |
| Type | Mona Sans (OFL), served by the app. Wide headings (`font-stretch`), data at normal width |

The values live in `web/src/styles/base.css`. If you change a stem colour, re-check colour-blind separation and contrast.

## Rules

- **The track shape** (`web/src/components/shape/`) is the product's signature: the library list, the player and the welcome screen
  use it. Each column is a moment in the track; its height is the energy, split among the stems that are playing.
- The arrangement looks like a DAW: one track per stem, with its M, S and volume.
- The player is always at the bottom. A stem's colour dims when it is not playing.
- Each tab answers one question. The first one is the **Summary** (Resumen): one sentence per aspect, with a path to the detail.
- The review controls (✓ ✗ ?) appear only in review mode.
- On-screen text describes what the producer does, not how the system is built: no "backend", "job" or "endpoint" on screen.
