# ADR-0003: Microtiming is measured relative to the kick, on a robustly fitted grid

- Status: accepted
- Date: 2026-12-16

## Context

"The snare is 15 ms behind" needs a reference. From the audio there is no way to know where the DAW's click or the drummer's click was:
if the whole band plays 10 ms late, the audio is indistinguishable from a band playing on time. Only the **relationships** between
instruments and the **shape** of the groove (swing, accents, spread) are identifiable.

## Decision

1. **Grid.** The tempo is estimated by autocorrelation of the drum onsets (with a log-normal prior centred at 120 BPM)
   and tracked with a PLL over the hits that land on the beat (±10% of the beat, to exclude swung sixteenths).
   - If the drift relative to a constant tempo is less than 10 ms peak to peak, the track is declared **recorded to a click** and a robust linear fit is used (sub-ms precision).
   - Otherwise the grid follows the tempo, smoothed over 2 bars so that periodic offsets (snare on 2 and 4) are not absorbed into the grid.
2. **Anchoring.** The grid phase is shifted so that the median kick on the beats is at 0 ms. All offsets are "relative to the kick".
   In electronic music the kick *is* the grid; in played music, "snare behind the kick" is how musicians talk.
   Without enough kick (< 8 hits) the grid is anchored to the median of all instruments, and the report says so.
3. **Swing** with the MPC/Ableton definition: 50% is straight and 66.7% is triplet, for sixteenths and eighths separately.
   If a ternary fit explains the hits better than a binary one, a ternary *feel* (shuffle) is reported.
4. **Humanisation** = robust spread (MAD) of each hit relative to the median of its position, minus the detector's noise floor (calibrated with the synthetic eval), subtracted in quadrature.

## Consequences

- The numbers are comparable across songs and DAWs.
- Evaluation compares relative quantities (snare−kick offset, swing, humanisation), never the absolute phase.
