"""Regressions for the bugs of the 2026-12-18 review (docs/eval-notes.md, finding 25)."""

import errno
import pickle

import mido
import numpy as np
import pytest
import soundfile as sf

from decomposer.analyzers.groove import GrooveTemplate
from decomposer.analyzers.separation import Stems
from decomposer.analyzers.tonal import estimate_key, measure_loudness
from decomposer.audio import Audio, UnsupportedAudio, load_audio
from decomposer.core.cache import DiskCache
from decomposer.core.graph import AnalyzerSkipped

SR = 22050


def _triad(freqs, dur, amp):
    t = np.arange(int(dur * SR)) / SR
    return amp * sum(np.sin(2 * np.pi * f * t) for f in freqs)


def test_a_quiet_tail_does_not_decide_the_key():
    loud = np.concatenate(
        [_triad(c, 4, 0.2) for c in ((262, 330, 392), (349, 440, 523), (392, 494, 587))]
    )
    tail = np.concatenate(
        [_triad(c, 8, 0.0002) for c in ((370, 466, 554), (494, 622, 740), (554, 698, 831))]
    )
    x = np.concatenate([loud, loud, tail, tail])
    k = estimate_key(np.zeros_like(x), x, np.zeros_like(x), SR)
    assert k.key.value in ("C major", "A minor", "G major"), k  # not the F# major of the tail


def test_silence_has_no_loudness():
    with pytest.raises(AnalyzerSkipped):
        measure_loudness(np.zeros((2, SR * 5), np.float32), SR)


def test_a_full_disk_does_not_fail_the_analysis(tmp_path, monkeypatch):
    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    c = DiskCache(tmp_path)
    monkeypatch.setattr(pickle, "dump", full)
    c.put("aa1", 1)
    assert not c.get("aa1")[0] and not list(tmp_path.rglob("*.tmp"))


def test_stems_keep_their_balance(tmp_path):
    from decomposer.exporters.media import export_media

    t = np.arange(44100) / 44100
    tone = np.sin(2 * np.pi * 220 * t).astype(np.float32)
    stems = Stems(
        {"drums": Audio.from_mono(1.4 * tone, 44100), "bass": Audio.from_mono(0.7 * tone, 44100)},
        "demucs:test",
        1.0,
    )
    export_media(Audio.from_mono(0.5 * tone, 44100), stems, tmp_path)
    rms = {
        n: np.std(sf.read(str(tmp_path / f"stems/{n}.mp3"))[0]) for n in ("drums", "bass", "mix")
    }
    assert rms["drums"] / rms["bass"] == pytest.approx(2.0, rel=0.03)
    assert rms["bass"] / rms["mix"] == pytest.approx(1.4, rel=0.03)


def test_groove_keeps_rolls_even_and_notes_whole(tmp_path):
    from decomposer.exporters.midi import apply_groove

    tpl = GrooveTemplate(
        steps_per_beat=4, beats_per_bar=4, offsets_beats=[0.0, 0.06] * 8, velocities=[1.0] * 16,
        has_data=[True] * 16, reference_bpm=126,
    )  # fmt: skip
    mid, tr = mido.MidiFile(ticks_per_beat=960), mido.MidiTrack()
    mid.tracks.append(tr)
    for _ in range(16):  # full-length 32nds on one pitch
        tr.append(mido.Message("note_on", note=42, velocity=90, time=0))
        tr.append(mido.Message("note_off", note=42, velocity=0, time=120))
    mid.save(str(tmp_path / "in.mid"))
    apply_groove(tmp_path / "in.mid", tpl, tmp_path / "out.mid", timing=1.0)
    t, ons, sounding = 0, [], 0
    for m in mido.MidiFile(str(tmp_path / "out.mid")).tracks[0]:
        t += m.time
        if m.type == "note_on" and m.velocity:
            assert sounding == 0  # the previous note ended before this one started
            sounding += 1
            ons.append(t)
        elif m.type in ("note_on", "note_off"):
            sounding -= 1
    assert ons[2] == 240 + round(0.06 * 960) and ons[1] == 120 + round(0.03 * 960)
    assert min(np.diff(ons)) > 80


def test_a_dj_set_is_refused_before_decoding(tmp_path, monkeypatch):
    sf.write(str(tmp_path / "set.wav"), np.zeros(8000 * 90), 8000)
    monkeypatch.setenv("DECOMPOSER_MAX_MINUTES", "1")
    with pytest.raises(UnsupportedAudio, match="máximo"):
        load_audio(tmp_path / "set.wav")


def test_a_job_that_kills_the_process_is_not_retried_forever(tmp_path):
    from decomposer.api.jobs import MAX_ATTEMPTS, Job, JobStore, Worker

    store = JobStore(tmp_path)
    store.save(Job("abc1", "x.wav", "input.wav", status="running", attempts=MAX_ATTEMPTS))
    w = Worker(store, lambda *a: {})
    w._loop = lambda: None
    w.start()
    assert store.get("abc1").status == "error" and w.q.empty()


def test_an_analysis_that_dies_does_not_take_the_app_down(tmp_path, monkeypatch):
    from decomposer.api import runner
    from decomposer.api.jobs import Job, friendly_error

    monkeypatch.setattr(runner, "_child", _killed)
    with pytest.raises(MemoryError) as e:
        runner.run_isolated(
            Job("a", "x.wav", "i.wav"), tmp_path / "x.wav", tmp_path, print, "hpss", tmp_path
        )
    assert "memoria" in friendly_error(e.value)


def _killed(*args):  # what the system does to a process that eats all the memory
    import os
    import signal

    os.kill(os.getpid(), signal.SIGKILL)


def test_stems_have_a_constant_bitrate(tmp_path):
    """Browsers place a jump by bitrate: with a variable one, stems lose sync with each other."""
    from decomposer.exporters.media import write_mp3

    sizes = []
    noise = np.random.default_rng(0).normal(0, 0.2, 44100 * 5).astype(np.float32)
    for x in (np.zeros(44100 * 5, np.float32), noise):
        write_mp3(tmp_path / "a.mp3", Audio.from_mono(x, 44100))
        sizes.append((tmp_path / "a.mp3").stat().st_size)
    assert sizes[0] == sizes[1]
