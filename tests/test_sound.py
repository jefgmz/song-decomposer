import json

import numpy as np

from decomposer.analyzers.sound import SoundReport, analyze_sound, render_markdown_sound
from decomposer.eval.synth_sound import SoundScene, render_scene


def _sound(scene: SoundScene) -> SoundReport:
    r = render_scene(scene)
    return analyze_sound(r.mix, r.stems, r.grid, r.hits)


def test_known_sidechain_on_the_pad_is_measured():
    rep = _sound(SoundScene(duck_db=-8.0, release_ms=120.0))
    sc = rep.sidechain
    assert sc.detected.value and sc.detected.confidence >= 0.5
    assert sc.target == "other"
    assert abs(sc.depth_db + 8.0) <= 2.0
    assert abs(sc.release_ms - 120.0) <= 40.0
    assert len(sc.curve) == 32 and min(sc.curve) < -3.0


def test_slow_shallow_and_fast_deep_pumping():
    slow = _sound(SoundScene(duck_db=-4.0, release_ms=200.0)).sidechain
    assert slow.detected.value
    assert abs(slow.depth_db + 4.0) <= 2.0 and abs(slow.release_ms - 200.0) <= 40.0
    fast = _sound(
        SoundScene(duck_db=-12.0, release_ms=60.0, duck_targets=("other", "bass"), bass="sustained")
    ).sidechain
    assert fast.detected.value
    assert abs(fast.depth_db + 12.0) <= 2.0 and abs(fast.release_ms - 60.0) <= 40.0
    assert {s.stem for s in fast.per_stem if s.detected} == {"bass", "other"}


def test_offbeat_bass_without_ducking_is_not_sidechain():
    """Off-beat bass notes leave the bass quiet on the kick and loud on the "&": arrangement, not
    ducking. With no pad, nothing is held over the kicks: no evidence either way."""
    rep = _sound(SoundScene(duck_db=None, pad=False, bass="offbeat"))
    assert not rep.sidechain.detected.value
    rep = _sound(SoundScene(duck_db=None, bass="offbeat"))  # an unducked pad over it
    assert not rep.sidechain.detected.value
    assert rep.sidechain.detected.confidence >= 0.4  # held pad, no dip: evidence of absence


def test_mono_sub_and_wide_pad():
    rep = _sound(SoundScene(pad_width="wide"))
    st = rep.stereo
    assert st.sub_mono.value and st.sub_mono.confidence >= 0.8
    w = {b.name: b.width for b in st.by_band}
    assert w["sub"] < 0.05 and w["mid"] > 0.6 and w["low_mid"] > 0.6
    assert st.width > 0.5
    narrow = _sound(SoundScene(pad_width="mono", sub_stereo=True)).stereo
    assert not narrow.sub_mono.value
    assert narrow.width < st.width


def test_mono_file_reports_zero_width():
    r = render_scene(SoundScene(pad_width="mono"))
    from decomposer.audio import Audio

    mono = Audio(r.mix.samples[:1], r.mix.sr)
    rep = analyze_sound(mono, r.stems, r.grid, r.hits)
    assert rep.stereo.width == 0.0 and rep.stereo.mono_file
    assert rep.stereo.sub_mono.confidence <= 0.5


def test_report_matches_the_api_contract():
    rep = _sound(SoundScene())
    d = json.loads(rep.model_dump_json())
    assert set(d) == {
        "spectral_balance",
        "stereo",
        "sidechain",
        "dynamics",
        "attributes",
        "summary",
    }
    assert set(d["sidechain"]) == {"detected", "depth_db", "release_ms", "target", "curve"}
    assert set(d["stereo"]) == {"width", "by_band", "sub_mono", "correlation"}
    assert [b["name"] for b in d["spectral_balance"]["bands"]][0] == "sub"
    assert abs(np.mean([b["db"] for b in d["spectral_balance"]["bands"]])) < 0.05
    assert {a["key"] for a in d["attributes"]} >= {"sub_mono", "sidechain", "brillo", "ancho"}
    md = render_markdown_sound(rep)
    assert md[0] == "## Estética de sonido" and any("bombean" in s for s in rep.summary)
