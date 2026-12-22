"""Ableton Live project (.als): stems and MIDI already on their tracks, sections as locators.

A Live set is gzipped XML with no public schema. Instead of writing one from scratch (or shipping
Ableton's files, which are not ours to redistribute) the set is built on the default template of the Live
installed on the user's machine: its tracks are copied, and only names, clips, locators and tempo change.
The template's version is kept, so the set opens in that Live or newer.

Only for constant-tempo songs: unwarped stems and MIDI share one tempo.
"""

from __future__ import annotations

import copy
import gzip
import os
import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import mido

TEMPLATE_NAME = "ableton-template.als"
APP_GLOB = "Ableton Live*.app/Contents/App-Resources/Builtin/Templates/DefaultLiveSet.als"
# Live palette indexes: warm for drums, blue for bass, pink for vocals, green for the rest.
COLORS = {"drums": 1, "bass": 9, "vocals": 12, "other": 5, "mix": 13}


class NoTemplate(Exception):
    """No Ableton Live template found: the package goes without the .als."""


def find_template(data_dir: Path | None = None, apps: Path = Path("/Applications")) -> Path | None:
    """$DECOMPOSER_ABLETON_TEMPLATE, the copy in the data folder, or the newest installed Live."""
    env = os.environ.get("DECOMPOSER_ABLETON_TEMPLATE")
    for p in (Path(env) if env else None, data_dir / TEMPLATE_NAME if data_dir else None):
        if p is not None and p.is_file():
            return p

    def version(p: Path) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", p.parts[len(apps.parts)])]

    found = sorted(apps.glob(APP_GLOB), key=version) if apps.is_dir() else []
    return found[-1] if found else None


def remember_template(data_dir: Path) -> None:
    """Copy the installed Live's template to the data folder, so Docker (which cannot see
    /Applications) builds projects too."""
    target = data_dir / TEMPLATE_NAME
    src = find_template()
    if src is not None and not target.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)


@dataclass
class AudioStem:
    key: str  # drums | bass | vocals | other | mix
    name: str
    relative_path: str  # inside the project folder, "Samples/Imported/x.flac"
    seconds: float
    frames: int
    sample_rate: int
    size: int
    muted: bool = False


@dataclass
class MidiPart:
    key: str
    name: str
    path: Path


def _set(node: ET.Element, path: str, value: object) -> None:
    el = node.find(path)
    if el is None:
        raise NoTemplate(f"the Ableton template has no {path}")
    if isinstance(value, bool):
        value = "true" if value else "false"
    el.set("Value", str(value))


def _is_pointee(el: ET.Element) -> bool:
    """Elements whose Id lives in the set-wide id space that automation points at."""
    return "Id" in el.attrib and (
        el.tag == "Pointee" or el.tag.endswith("Target") or el.tag.startswith("ControllerTargets")
    )


class _Ids:
    def __init__(self, root: ET.Element) -> None:
        self.next = max([int(e.get("Id")) for e in root.iter() if _is_pointee(e)], default=0) + 1

    def renumber(self, track: ET.Element) -> None:
        new: dict[str, str] = {}
        for el in track.iter():
            if _is_pointee(el):
                new[el.get("Id", "")] = str(self.next)
                el.set("Id", str(self.next))
                self.next += 1
        for el in track.iter("PointeeId"):
            el.set("Value", new.get(el.get("Value", ""), el.get("Value", "")))


_CLIP_HEAD = """
<LomId Value="0" /><LomIdView Value="0" />
<CurrentStart Value="0" /><CurrentEnd Value="{beats}" />
<Loop><LoopStart Value="0" /><LoopEnd Value="{loop_end}" /><StartRelative Value="0" />
<LoopOn Value="false" /><OutMarker Value="{loop_end}" /><HiddenLoopStart Value="0" />
<HiddenLoopEnd Value="{loop_end}" /></Loop>
<Name Value="" /><Annotation Value="" /><Color Value="{color}" /><LaunchMode Value="0" />
<LaunchQuantisation Value="0" />
<TimeSignature><TimeSignatures><RemoteableTimeSignature Id="0"><Numerator Value="4" />
<Denominator Value="4" /><Time Value="0" /></RemoteableTimeSignature></TimeSignatures></TimeSignature>
<Envelopes><Envelopes /></Envelopes>
<ScrollerTimePreserver><LeftTime Value="0" /><RightTime Value="{beats}" /></ScrollerTimePreserver>
<TimeSelection><AnchorTime Value="0" /><OtherTime Value="0" /></TimeSelection>
<Legato Value="false" /><Ram Value="false" /><GrooveSettings><GrooveId Value="-1" /></GrooveSettings>
<Disabled Value="false" /><VelocityAmount Value="0" />
<FollowAction><FollowTime Value="4" /><IsLinked Value="true" /><LoopIterations Value="1" />
<FollowActionA Value="4" /><FollowActionB Value="0" /><FollowChanceA Value="100" />
<FollowChanceB Value="0" /><JumpIndexA Value="1" /><JumpIndexB Value="1" />
<FollowActionEnabled Value="false" /></FollowAction>
<Grid><FixedNumerator Value="1" /><FixedDenominator Value="16" /><GridIntervalPixel Value="20" />
<Ntoles Value="2" /><SnapToGrid Value="true" /><Fixed Value="false" /></Grid>
<FreezeStart Value="0" /><FreezeEnd Value="0" /><IsWarped Value="{warped}" /><TakeId Value="1" />
"""


def _clip(
    tag: str, name: str, beats: float, loop_end: float, warped: bool, color: int, body: str
) -> ET.Element:
    head = _CLIP_HEAD.format(
        beats=repr(beats), loop_end=repr(loop_end), warped=str(warped).lower(), color=color
    )
    clip = ET.fromstring(f'<{tag} Id="1" Time="0">{head}{body}</{tag}>')
    _set(clip, "Name", name)
    return clip


def _audio_clip(s: AudioStem, bpm: float) -> ET.Element:
    beats = s.seconds * bpm / 60.0
    body = f"""
<SampleRef><FileRef><RelativePathType Value="3" /><RelativePath Value="" /><Path Value="" />
<Type Value="1" /><LivePackName Value="" /><LivePackId Value="" /><OriginalFileSize Value="{s.size}" />
<OriginalCrc Value="0" /></FileRef><LastModDate Value="0" /><SourceContext />
<SampleUsageHint Value="0" /><DefaultDuration Value="{s.frames}" />
<DefaultSampleRate Value="{s.sample_rate}" /></SampleRef>
<Onsets><UserOnsets /><HasUserOnsets Value="false" /></Onsets>
<WarpMode Value="0" /><GranularityTones Value="30" /><GranularityTexture Value="65" />
<FluctuationTexture Value="25" /><TransientResolution Value="6" /><TransientLoopMode Value="2" />
<TransientEnvelope Value="100" /><ComplexProFormants Value="100" /><ComplexProEnvelope Value="128" />
<Sync Value="true" /><HiQ Value="true" /><Fade Value="false" />
<Fades><FadeInLength Value="0" /><FadeOutLength Value="0" /><ClipFadesAreInitialized Value="true" />
<CrossfadeInState Value="0" /><FadeInCurveSkew Value="0" /><FadeInCurveSlope Value="0" />
<FadeOutCurveSkew Value="0" /><FadeOutCurveSlope Value="0" /><IsDefaultFadeIn Value="true" />
<IsDefaultFadeOut Value="true" /></Fades>
<PitchCoarse Value="0" /><PitchFine Value="0" /><SampleVolume Value="1" />
<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" />
<WarpMarker Id="1" SecTime="{60.0 / bpm / 32!r}" BeatTime="0.03125" /></WarpMarkers>
<SavedWarpMarkersForStretched /><MarkersGenerated Value="false" /><IsSongTempoMaster Value="false" />
"""
    # An unwarped clip measures its loop in seconds and its place in the arrangement in beats.
    clip = _clip("AudioClip", s.name, beats, s.seconds, False, COLORS.get(s.key, 0), body)
    _set(clip, "SampleRef/FileRef/RelativePath", s.relative_path)
    return clip


def read_notes(path: Path) -> list[tuple[float, float, int, int]]:
    """(start, duration, pitch, velocity) in beats."""
    mid = mido.MidiFile(str(path))
    out = []
    for track in mid.tracks:
        t = 0
        sounding: dict[int, tuple[int, int]] = {}
        for m in track:
            t += m.time
            if m.type == "note_on" and m.velocity > 0:
                sounding[m.note] = (t, m.velocity)
            elif m.type in ("note_on", "note_off") and m.note in sounding:
                start, vel = sounding.pop(m.note)
                tpb = mid.ticks_per_beat
                out.append((start / tpb, max(t - start, 1) / tpb, m.note, vel))
    return sorted(out)


def _midi_clip(p: MidiPart) -> ET.Element:
    notes = read_notes(p.path)
    end = max((s + d for s, d, _, _ in notes), default=4.0)
    beats = float(4 * int(-(-end // 4)))  # up to the end of the last bar
    clip = _clip("MidiClip", p.name, beats, beats, True, COLORS.get(p.key, 0), """
<Notes><KeyTracks /><PerNoteEventStore><EventLists /></PerNoteEventStore>
<NoteIdGenerator><NextId Value="1" /></NoteIdGenerator></Notes>
<BankSelectCoarse Value="-1" /><BankSelectFine Value="-1" /><ProgramChange Value="-1" />
<NoteEditorFoldInZoom Value="-1" /><NoteEditorFoldInScroll Value="0" />
<NoteEditorFoldOutZoom Value="128" /><NoteEditorFoldOutScroll Value="0" />
<NoteEditorFoldScaleZoom Value="-1" /><NoteEditorFoldScaleScroll Value="0" />
<ScaleInformation><RootNote Value="0" /><Name Value="Major" /></ScaleInformation>
<IsInKey Value="false" /><NoteSpellingPreference Value="3" /><PreferFlatRootNote Value="false" />
<ExpressionGrid><FixedNumerator Value="1" /><FixedDenominator Value="16" />
<GridIntervalPixel Value="20" /><Ntoles Value="2" /><SnapToGrid Value="false" />
<Fixed Value="false" /></ExpressionGrid>""")  # fmt: skip
    key_tracks = clip.find("Notes/KeyTracks")
    note_id = 1
    for i, pitch in enumerate(sorted({n[2] for n in notes})):
        kt = ET.SubElement(key_tracks, "KeyTrack", Id=str(i))
        box = ET.SubElement(kt, "Notes")
        for start, dur, p_, vel in notes:
            if p_ != pitch:
                continue
            ET.SubElement(box, "MidiNoteEvent", Time=repr(start), Duration=repr(dur), Velocity=str(vel),
                          VelocityDeviation="0", OffVelocity="64", Probability="1", IsEnabled="true",
                          NoteId=str(note_id))  # fmt: skip
            note_id += 1
        ET.SubElement(kt, "MidiKey", Value=str(pitch))
    _set(clip, "Notes/NoteIdGenerator/NextId", note_id)
    return clip


def build_set(
    template: Path,
    bpm: float,
    midi: list[MidiPart],
    stems: list[AudioStem],
    locators: list[tuple[float, str]],
) -> bytes:
    """The .als file: one track per part, clips at bar 1, locators as (beat, name)."""
    try:
        root = ET.fromstring(gzip.decompress(template.read_bytes()))
    except (OSError, EOFError, ET.ParseError) as e:
        raise NoTemplate(f"could not read the Ableton template: {e}") from e
    live = root.find("LiveSet")
    tracks = live.find("Tracks") if live is not None else None
    if live is None or tracks is None:
        raise NoTemplate("the Ableton template has no tracks")
    models = {tag: tracks.find(tag) for tag in ("MidiTrack", "AudioTrack")}
    if any(m is None for m in models.values()):
        raise NoTemplate("the Ableton template needs a MIDI track and an audio track")
    ids = _Ids(root)
    track_id = max(int(t.get("Id", 0)) for t in tracks) + 1
    returns = [t for t in tracks if t.tag == "ReturnTrack"]
    for t in list(tracks):
        tracks.remove(t)

    events = {"MidiTrack": "ClipTimeable", "AudioTrack": "Sample"}
    plan = [("MidiTrack", p.key, p.name, _midi_clip(p), False) for p in midi]
    plan += [("AudioTrack", s.key, s.name, _audio_clip(s, bpm), s.muted) for s in stems]
    for tag, key, name, clip, muted in plan:
        t = copy.deepcopy(models[tag])
        t.set("Id", str(track_id))
        track_id += 1
        ids.renumber(t)
        _set(t, "Name/UserName", name)
        _set(t, "Name/EffectiveName", name)
        _set(t, "Color", COLORS.get(key, 0))
        _set(t, "DeviceChain/Mixer/Speaker/Manual", not muted)
        box = t.find(f"DeviceChain/MainSequencer/{events[tag]}/ArrangerAutomation/Events")
        if box is None:
            raise NoTemplate("the Ableton template has no arrangement view")
        box.append(clip)
        tracks.append(t)
    for t in returns:
        tracks.append(t)

    master = (
        live.find("MasterTrack") if live.find("MasterTrack") is not None else live.find("MainTrack")
    )
    tempo = master.find("DeviceChain/Mixer/Tempo") if master is not None else None
    if tempo is None:
        raise NoTemplate("the Ableton template has no tempo")
    _set(tempo, "Manual", repr(float(bpm)))
    target = tempo.find("AutomationTarget").get("Id")
    for env in master.iter("AutomationEnvelope"):
        if env.find("EnvelopeTarget/PointeeId").get("Value") == target:
            for ev in env.iter("FloatEvent"):
                ev.set("Value", repr(float(bpm)))

    box = live.find("Locators/Locators")
    for i, (beat, name) in enumerate(locators):
        loc = ET.SubElement(box, "Locator", Id=str(i))
        for tag, v in (("LomId", "0"), ("Time", repr(float(beat))), ("Name", name), ("Annotation", ""),
                       ("IsSongStart", "false")):  # fmt: skip
            ET.SubElement(loc, tag, Value=v)
    _set(live, "NextPointeeId", ids.next)
    xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    return gzip.compress(xml)
