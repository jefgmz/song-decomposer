import numpy as np

from decomposer.analyzers.drums import detect_drums
from decomposer.analyzers.grid import fit_grid
from decomposer.eval.synth import generate, render, scenario


def test_section_changes_pick_the_bar_one_that_four_on_the_floor_cannot():
    """Kick on every beat + clap on 2 and 4 look the same shifted by two beats. The loudness jumps of
    the sections (every 4 bars here) decide; the audio starts on beat 3 of a bar."""
    perf = generate(scenario("tech_house_mix", bars=24, with_pad=False, bass="none"))
    r = render(perf)
    x, sr = r.drums.mono(), r.drums.sr
    beats = perf.beats
    period = beats[1] - beats[0]
    gain = np.ones_like(x)
    for bar in range(24):
        if (bar // 4) % 2 == 0:  # quiet 4-bar sections, loud ones in between
            a, b = int(beats[bar * 4] * sr), int((beats[bar * 4] + 4 * period) * sr)
            gain[a:b] = 0.25
    x = x * gain
    cut = int((beats[2]) * sr)  # start the audio on beat 3 of bar 1
    x = x[cut:]
    true_downbeats = beats[::4] - beats[2]

    raw = detect_drums(x, sr)
    g = fit_grid(raw, len(x) / sr, mix=x, sr=sr)
    found = g.beats[g.downbeat_index :: 4]
    err = np.min(np.abs(found[:, None] - true_downbeats[None, :]), axis=1)
    assert np.median(err) < 0.02, (found[:4], true_downbeats[:4])
