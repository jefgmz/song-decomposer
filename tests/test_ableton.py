"""The .als exporter, on a minimal stand-in for Live's template (the real one is not redistributable)."""

import gzip
import xml.etree.ElementTree as ET

import mido
import pytest

from decomposer.exporters import ableton as ab


def _track(tag: str, tid: int, box: str, base: int) -> str:
    return f"""<{tag} Id="{tid}"><Name><EffectiveName Value="1" /><UserName Value="" /></Name><Color Value="0" />
<AutomationEnvelopes><Envelopes><AutomationEnvelope Id="0"><EnvelopeTarget><PointeeId Value="{base}" />
</EnvelopeTarget></AutomationEnvelope></Envelopes></AutomationEnvelopes>
<DeviceChain><Mixer><Speaker><Manual Value="true" /><AutomationTarget Id="{base}" /></Speaker></Mixer>
<MainSequencer><Pointee Id="{base + 1}" /><{box}><ArrangerAutomation><Events /></ArrangerAutomation></{box}>
</MainSequencer></DeviceChain></{tag}>"""


@pytest.fixture
def template(tmp_path):
    xml = f"""<Ableton MajorVersion="5"><LiveSet><NextPointeeId Value="100" /><Tracks>
{_track("MidiTrack", 12, "ClipTimeable", 20)}{_track("AudioTrack", 8, "Sample", 30)}
<ReturnTrack Id="2"><Pointee Id="40" /></ReturnTrack></Tracks>
<MasterTrack><AutomationEnvelopes><Envelopes><AutomationEnvelope Id="1"><EnvelopeTarget><PointeeId Value="8" />
</EnvelopeTarget><Automation><Events><FloatEvent Id="0" Time="-63072000" Value="120" /></Events></Automation>
</AutomationEnvelope></Envelopes></AutomationEnvelopes><DeviceChain><Mixer><Tempo><Manual Value="120" />
<AutomationTarget Id="8" /></Tempo></Mixer></DeviceChain></MasterTrack>
<Locators><Locators /></Locators></LiveSet></Ableton>"""
    p = tmp_path / "t.als"
    p.write_bytes(gzip.compress(xml.encode()))
    return p


def test_set_holds_stems_midi_tempo_and_locators(template, tmp_path):
    mid, tr = mido.MidiFile(ticks_per_beat=480), mido.MidiTrack()
    mid.tracks.append(tr)
    tr += [
        mido.Message("note_on", note=36, velocity=100, time=0),
        mido.Message("note_off", note=36, time=240),
        mido.Message("note_on", note=38, velocity=90, time=2000),
        mido.Message("note_off", note=38, time=120),
    ]
    mid.save(str(tmp_path / "d.mid"))
    stems = [
        ab.AudioStem("drums", "Batería", "stems/bateria.flac", 60.0, 60 * 44100, 44100, 1234),
        ab.AudioStem(
            "mix", "Mix original", "stems/mix (original).flac", 60.0, 60 * 44100, 44100, 99, True
        ),
    ]
    midi = [ab.MidiPart("drums", "Batería MIDI", tmp_path / "d.mid")]
    data = ab.build_set(template, 126.0, midi, stems, [(0.0, "Intro"), (96.0, "Drop 1")])
    root = ET.fromstring(gzip.decompress(data))

    tracks = list(root.find("LiveSet/Tracks"))
    assert [t.tag for t in tracks] == ["MidiTrack", "AudioTrack", "AudioTrack", "ReturnTrack"]
    assert tracks[1].find("Name/UserName").get("Value") == "Batería"
    assert [t.find("DeviceChain/Mixer/Speaker/Manual").get("Value") for t in tracks[1:3]] == [
        "true",
        "false",
    ]
    clip = root.find(".//AudioClip")
    assert float(clip.find("CurrentEnd").get("Value")) == pytest.approx(126.0)  # beats
    assert float(clip.find("Loop/LoopEnd").get("Value")) == 60.0  # seconds: not warped
    assert clip.find("SampleRef/FileRef/RelativePath").get("Value") == "stems/bateria.flac"
    notes = [(float(n.get("Time")), n.get("Velocity")) for n in root.iter("MidiNoteEvent")]
    assert notes == [(0.0, "100"), (pytest.approx(2240 / 480), "90")]
    assert float(root.find(".//MidiClip/CurrentEnd").get("Value")) == 8.0  # whole bars
    assert root.find(".//Tempo/Manual").get("Value") == "126.0"
    assert root.find(".//FloatEvent").get("Value") == "126.0"
    assert [x.find("Name").get("Value") for x in root.iter("Locator")] == ["Intro", "Drop 1"]

    # Live refuses a set with repeated pointee ids, or automation that points nowhere.
    ids = [int(e.get("Id")) for e in root.iter() if ab._is_pointee(e)]
    assert len(ids) == len(set(ids)) and int(root.find("LiveSet/NextPointeeId").get("Value")) > max(
        ids
    )
    assert all(int(p.get("Value")) in ids for p in root.iter("PointeeId"))


def test_newest_installed_live_is_the_template(tmp_path, monkeypatch):
    monkeypatch.delenv("DECOMPOSER_ABLETON_TEMPLATE", raising=False)
    for v in ("9 Suite", "12 Lite", "11 Suite"):
        p = (
            tmp_path
            / f"Ableton Live {v}.app/Contents/App-Resources/Builtin/Templates/DefaultLiveSet.als"
        )
        p.parent.mkdir(parents=True)
        p.touch()
    assert "Live 12 Lite" in str(ab.find_template(apps=tmp_path))
    assert ab.find_template(apps=tmp_path / "none") is None


def test_a_broken_template_is_reported(tmp_path):
    (tmp_path / "x.als").write_bytes(b"not gzip")
    with pytest.raises(ab.NoTemplate):
        ab.build_set(tmp_path / "x.als", 120, [], [], [])
