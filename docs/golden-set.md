# Golden set: how to annotate songs

The golden set is the product's subjective ground truth: what a producer hears. It measures what no dataset provides.

## Which songs

- 30–50 songs you know very well and have as WAV/FLAC/MP3 on your computer (the audio is **not** committed to the repo).
- Start with **tech house** (what the collection has most of). Then 5–10 each of rock, pop, reggae and urban.

## Format

One YAML file per song in `golden/annotations/` (the audio stays wherever you keep it and is referenced by path):

```yaml
file: ~/Music/golden/artist - title.wav
genre: tech house
bpm: 126            # if you know it for sure (Beatport, Rekordbox)
key: A minor        # optional
groove:
  feel: binary          # binary | ternary
  swing_16: 54          # your estimate: 50 straight … 66 triplet
  timing_style: quantized   # quantized | lightly_humanized | human
  notes: "swung hats, clap a hair behind"
patterns: [four_on_the_floor]
bass:
  role: offbeat          # locked_to_kick | offbeat | melodic
  protagonist: false
sections:                 # optional: starting bar (1-based)
  - {bar: 1, label: intro}
  - {bar: 33, label: breakdown}
  - {bar: 49, label: drop}
free_notes: "heavy sidechain on the pad, the bass breathes with the kick"
```

You don't need to fill in everything. A partial annotation is already useful. What matters is that what you write down is what you *surely* hear.
