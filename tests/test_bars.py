import numpy as np
import pytest

from decomposer.analyzers.bars import bar_of, bar_starts
from decomposer.analyzers.drums import DrumHits
from decomposer.eval.synth_structure import StructureSpec, render_structure
from decomposer.exporters.midi import PPQ, tick_map


@pytest.mark.parametrize("lead_in", [0.0, 0.005, 0.25, 0.96])
def test_report_and_midi_number_bars_the_same(lead_in):
    """ "Compás 33" in the app must be bar 33 in the DAW, wherever in a bar the audio starts."""
    part = StructureSpec(form=(("intro", 8),), lead_in_s=lead_in)
    grid = render_structure(part).grid
    starts = bar_starts(grid)
    ticks = tick_map(grid, DrumHits({}, "test", 1.0)).ticks(starts)
    assert np.all(np.abs(ticks - np.arange(len(starts)) * 4 * PPQ) <= 1)
    assert starts[0] <= 0.06 < starts[1]  # bar 1 contains the start of the audio
    assert bar_of(grid, np.array([starts[3] + 0.01]))[0] == 3
