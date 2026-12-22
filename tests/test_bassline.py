import json

import mido
import numpy as np

from decomposer.analyzers.bassline import BasslineReport, analyze_bassline, render_markdown_bassline
from decomposer.analyzers.tonal import KeyReport
from decomposer.core.measure import Measured
from decomposer.eval.metrics import match_onsets
from decomposer.eval.synth_sound import (
    PEDAL_C_MAJOR,
    RIFF_G_SHARP_MINOR,
    WALKING_A_MINOR,
    BassScene,
    render_bassline,
)
from decomposer.exporters.bass_midi import bass_tick_map, write_bass_midi
from decomposer.exporters.midi import PPQ


def _run(scene: BassScene, key: KeyReport | None = None) -> BasslineReport:
    bass = scene.stems.get("bass")
    return analyze_bassline(bass.mono(), bass.sr, scene.grid, key, 1.0)


def _note_f1(rep: BasslineReport, scene: BassScene) -> float:
    est = np.array([n.start_s for n in rep.note_events])
    ref = np.array([n[0] for n in scene.notes])
    pairs = match_onsets(est, ref, 0.03)
    tp = sum(rep.note_events[i].pitch == scene.notes[j][2] for i, j in pairs)
    p, r = tp / len(est), tp / len(ref)
    return 2 * p * r / (p + r) if p + r else 0.0


def _key(name: str, conf: float) -> KeyReport:
    return KeyReport(key=Measured(value=name, confidence=conf), camelot="", alternatives=[])


def test_riff_notes_movement_and_key():
    scene = render_bassline(RIFF_G_SHARP_MINOR)
    rep = _run(scene, _key("G# major", 0.1))  # a wrong global key, as on Paper Moon
    assert _note_f1(rep, scene) >= 0.9
    assert rep.range == ("F#1", "D#2")
    assert rep.movement.value == "riff"
    assert rep.bass_key is not None and rep.bass_key.key == "G# minor"
    assert rep.key_support == "G# minor"
    assert max(rep.root_histogram, key=rep.root_histogram.get) == "G#"


def test_pedal_in_major_confirms_the_key():
    scene = render_bassline(PEDAL_C_MAJOR)
    rep = _run(scene, _key("C major", 0.8))
    assert _note_f1(rep, scene) >= 0.9
    assert rep.movement.value == "pedal" and rep.movement.confidence >= 0.5
    assert rep.bass_key.key == "C major" and rep.bass_key.mode_source == "bass"
    assert rep.key_support is None  # agrees with key.key


def test_walking_line():
    scene = render_bassline(WALKING_A_MINOR, pattern_beats=32, repeats=1)
    rep = _run(scene)
    assert _note_f1(rep, scene) >= 0.9
    assert rep.movement.value == "walking"
    assert rep.bass_key.key == "A minor"


def test_contract_and_midi(tmp_path):
    scene = render_bassline(RIFF_G_SHARP_MINOR, bpm=124.0)
    rep = _run(scene)
    d = json.loads(rep.model_dump_json())
    assert set(d) == {"notes", "range", "root_histogram", "movement", "key_support", "summary"}
    assert d["notes"] == len(rep.note_events) and isinstance(d["range"], list)
    assert render_markdown_bassline(rep)[0] == "## Línea de bajo"

    tm = bass_tick_map(scene.grid, rep.note_events)
    n = write_bass_midi(rep.note_events, tm, tmp_path / "bass.mid", grid=scene.grid)
    assert n == len(rep.note_events)
    mid = mido.MidiFile(str(tmp_path / "bass.mid"))
    tempos = [m for m in mid.tracks[0] if m.type == "set_tempo"]
    assert abs(mido.tempo2bpm(tempos[0].tempo) - 124.0) < 0.01
    t, ons = 0, []
    for m in mid.tracks[1]:
        t += m.time
        if m.type == "note_on" and m.velocity > 0:
            ons.append((t, m.note))
    assert len(ons) == n
    # First note: the "&" of beat 1 of the first played bar (tick 480 after it), G#1. Bar 1 of the
    # file is the bar containing the audio start, so the lead-in bars come first.
    g = scene.grid
    first_bar = int(tm.ticks(np.array([g.beats[g.downbeat_index]]))[0]) % (4 * PPQ)
    assert abs((ons[0][0] - first_bar) % (4 * PPQ) - PPQ // 2) <= 6 and ons[0][1] == 32
