"""Guitar Pro, MIDI and MusicXML files as the guitar side of a merge.

These hold notes on a page (bars and beats) and no recording. Each is read into
the same plain Score, its repeats are written out, and place_on_chart() finds
where every bar falls on a Clone Hero chart. The chart follows the recording, so
the notes then do too.

All positions are in quarter notes. Strings count from 0, the lowest.
"""
import io
import json
import os
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

import numpy as np

GUITAR_PRO = (".gp", ".gp3", ".gp4", ".gp5", ".gpx")
MIDI = (".mid", ".midi")
SHEET = (".musicxml", ".mxl", ".xml")
KINDS = GUITAR_PRO + MIDI + SHEET

GUITAR = [40, 45, 50, 55, 59, 64]       # standard tuning, low string first
BASS = [28, 33, 38, 43]
_KEY_BASES = [24, 36, 48, 60, 72, 84]
_KEY_TUNING = [-16, -9, -2, 5, 13, 20]
_LIMIT = 200_000_000                    # no score is this big unpacked


@dataclass
class Bar:
    length: float = 4.0
    beats: int = 4
    unit: int = 4
    section: str = ""
    opens: bool = False
    plays: int = 0              # times the repeat ending here is played
    endings: frozenset = frozenset()
    target: str = ""            # "segno", "coda" or "fine" stands here
    jump: str = ""              # "dacapo", "dasegnoalcoda", "dacoda", ...


@dataclass
class Track:
    name: str
    program: int = -1
    drums: bool = False
    strings: list = None        # open string pitches, lowest first
    capo: int = 0
    bars: list = field(default_factory=list)    # [[note dict]] as written
    role: str = ""
    notes: list = field(default_factory=list)   # in playing order, ties joined


@dataclass
class Score:
    title: str = ""
    artist: str = ""
    album: str = ""
    bars: list = field(default_factory=list)
    tracks: list = field(default_factory=list)
    kind: str = ""
    played: list = field(default_factory=list)  # [(bar, start)] in playing order


def kind_of(path):
    kind = os.path.splitext(path)[1].lower()
    return ("Guitar Pro" if kind in GUITAR_PRO else "MIDI" if kind in MIDI
            else "Sheet music" if kind in SHEET else "")


def is_score(path):
    """A file this can read. A Clone Hero chart is not one, nor is any odd .xml."""
    name = os.path.basename(path).lower()
    if name == "notes.mid" or not name.endswith(KINDS):
        return False
    if name.endswith(".xml"):
        try:
            with open(path, "rb") as fh:
                start = fh.read(4096)
        except OSError:
            return False
        return b"score-partwise" in start or b"s\0c\0o\0r\0e\0-\0p" in start
    return True


# ---------------------------------------------------------------------- names
def _from_file_name(path):
    name = os.path.splitext(os.path.basename(path))[0].replace("_", " ")
    name = re.sub(r"\s*[(\[](?:ver|version|v)?\s*\.?\d+[^)\]]*[)\]]", "", name, flags=re.I).strip()
    artist, dash, title = name.partition(" - ")
    return (artist.strip(), title.strip()) if dash else ("", name)


def song_name(path):
    """(artist, title), quickly: whole folders are searched by name."""
    artist = title = ""
    kind = os.path.splitext(path)[1].lower()
    try:
        if kind in (".gp3", ".gp4", ".gp5"):
            with open(path, "rb") as fh:
                head = fh.read(8192)
            at, words = 31, []
            for _ in range(4):          # title, subtitle, artist, album
                size = struct.unpack_from("<i", head, at)[0]
                count = head[at + 4]
                words.append(_plain(head[at + 5:at + 5 + count]))
                at += 4 + size
            title, artist = words[0], words[2]
        elif kind in (".gp", ".gpx"):
            about = _gpif(path).find("Score")
            title, artist = _text(about, "Title"), _text(about, "Artist")
        elif kind in SHEET:
            title, artist = _sheet_name(_sheet(path))
    except (OSError, ValueError, IndexError, struct.error, zipfile.BadZipFile,
            KeyError, ET.ParseError, EOFError):
        pass
    other = _from_file_name(path)
    return artist.strip() or other[0], title.strip() or other[1]


def _plain(raw):
    try:
        return raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace").strip()


def _text(element, path):
    return ((element.findtext(path) if element is not None else "") or "").strip()


# ------------------------------------------------------------ Guitar Pro 3 to 5
def _direction(name):
    return re.sub(r"[^a-z]", "", str(name or "").lower()).replace("dalsegno", "dasegno")


def _read_gp5(path):
    import guitarpro
    song = guitarpro.parse(path)
    score = Score(song.title, song.artist or song.words, song.album)
    slide, kind = guitarpro.SlideType, guitarpro.NoteType
    for head in song.measureHeaders:
        sign = head.timeSignature
        target = _direction(head.direction.name) if head.direction else ""
        score.bars.append(Bar(
            sign.numerator * 4 / sign.denominator.value, sign.numerator, sign.denominator.value,
            head.marker.title if head.marker else "", head.isRepeatOpen,
            head.repeatClose + 1 if head.repeatClose > 0 else 0,
            frozenset(n + 1 for n in range(8) if head.repeatAlternative >> n & 1),
            {"segnosegno": "segno", "doublecoda": "coda"}.get(target, target),
            _direction(head.fromDirection.name) if head.fromDirection else ""))
    for source in song.tracks:
        strings = [s.value for s in sorted(source.strings, key=lambda s: -s.number)]
        track = Track(source.name, source.channel.instrument,
                      source.isPercussionTrack or source.channel.isPercussionChannel,
                      strings, source.offset)
        for bar, measure in zip(score.bars, source.measures):
            notes = []
            for voice in measure.voices:
                at = 0.0
                for beat in voice.beats:
                    long = float(beat.duration.time) / 960
                    for n in beat.notes:
                        if n.type == kind.rest:
                            continue
                        fx, flags = n.effect, {}
                        string, fret = len(strings) - n.string, max(0, n.value)
                        if n.type == kind.dead:
                            flags["mt"] = True
                        for name, on in (("pm", fx.palmMute), ("vb", fx.vibrato or beat.effect.vibrato),
                                         ("ac", fx.accentuatedNote or fx.heavyAccentuatedNote),
                                         ("tr", fx.tremoloPicking), ("_ring", fx.letRing),
                                         ("_next", fx.hammer)):
                            if on:
                                flags[name] = True
                        if fx.harmonic:
                            flags["hm" if fx.harmonic.type == 1 else "hp"] = True
                        hand = beat.effect.slapEffect.value
                        if hand:
                            flags[("tp", "slp", "plk")[hand - 1]] = True
                        if fx.bend and fx.bend.points:      # a point of 2 is a half step
                            flags["_bend"] = [(p.position / fx.bend.maxPosition, p.value / 2)
                                              for p in fx.bend.points]
                        if slide.shiftSlideTo in fx.slides or slide.legatoSlideTo in fx.slides:
                            flags["_slide"] = True
                        elif slide.outDownwards in fx.slides:
                            flags["slu"] = max(0, fret - 5)
                        elif slide.outUpwards in fx.slides:
                            flags["slu"] = min(24, fret + 5)
                        if fx.grace and not fx.grace.isDead:
                            notes.append({"q": at - 0.125, "d": 0.125, "s": string, "f": fx.grace.fret,
                                          "fx": {"_slide": True} if fx.grace.transition.value == 1
                                          else {"_next": True} if fx.grace.transition.value == 3 else {}})
                        notes.append({"q": at, "d": long, "s": string, "f": fret, "fx": flags,
                                      "tie": n.type == kind.tie})
                    at += long
            track.bars.append(_inside(notes, bar))
        score.tracks.append(track)
    return score


def _inside(notes, bar):
    """A bar written too full runs into the next one on paper, never in play."""
    return [n for n in notes if n["q"] < bar.length - 1e-6]


# ------------------------------------------------------------ Guitar Pro 6 to 8
def _unpack_bcfz(raw):
    """The compressed .gpx container: single bytes and copies of earlier bytes."""
    bits = np.unpackbits(np.frombuffer(raw, np.uint8, offset=8)).tolist()
    size = struct.unpack_from("<I", raw, 4)[0]
    if size > _LIMIT:
        raise ValueError("the file is damaged")
    out, at = bytearray(), 0

    def number(count, backwards=False):
        nonlocal at
        piece = bits[at:at + count]
        if len(piece) < count:
            raise EOFError
        at += count
        value = 0
        for bit in reversed(piece) if backwards else piece:
            value = value * 2 + bit
        return value

    try:
        while len(out) < size:
            if number(1):
                width = number(4)
                back, count = number(width, True), number(width, True)
                start = len(out) - back
                if start < 0 or not back:
                    raise ValueError("the file is damaged")
                for k in range(min(back, count)):
                    out.append(out[start + k])
            else:
                for _ in range(number(2, True)):
                    out.append(number(8))
    except EOFError:
        pass
    return bytes(out)


def _bcfs_file(raw, wanted):
    """One file out of a .gpx container: 4 KB blocks listed by number."""
    data, block = raw[4:], 4096
    for at in range(block, len(data) - 0x98, block):
        if struct.unpack_from("<I", data, at)[0] != 2:
            continue
        name = data[at + 4:at + 131].split(b"\0")[0].decode("utf-8", "replace")
        if name != wanted:
            continue
        size, place, body = struct.unpack_from("<I", data, at + 0x8C)[0], at + 0x94, bytearray()
        while place + 4 <= len(data) and len(body) < size:
            number = struct.unpack_from("<I", data, place)[0]
            if not number:
                break
            body += data[number * block:(number + 1) * block]
            place += 4
        return bytes(body[:size])
    raise ValueError("there is no score inside")


def _gpif(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            name = next((n for n in zf.namelist() if n.lower().endswith("score.gpif")), None)
            if not name or zf.getinfo(name).file_size > _LIMIT:
                raise ValueError("there is no score inside")
            return ET.fromstring(zf.read(name))
    if raw[:4] == b"BCFZ":
        raw = _unpack_bcfz(raw)
    if raw[:4] == b"BCFS":
        return ET.fromstring(_bcfs_file(raw, "score.gpif"))
    raise ValueError("this is not a Guitar Pro file")


_VALUES = {"Long": 16, "DoubleWhole": 8, "Whole": 4, "Half": 2, "Quarter": 1, "Eighth": 1 / 2,
           "16th": 1 / 4, "32nd": 1 / 8, "64th": 1 / 16, "128th": 1 / 32, "256th": 1 / 64}


def _by_id(root, group):
    found = root.find(group)
    return {x.get("id"): x for x in (found if found is not None else ())}


def _properties(element):
    return {p.get("name"): p for p in element.findall("Properties/Property")} if element is not None else {}


def _amount(props, name, path="Float"):
    try:
        return float(props[name].findtext(path))
    except (KeyError, TypeError, ValueError):
        return None


def _gpif_rhythm(rhythm):
    long = _VALUES.get(_text(rhythm, "NoteValue"), 1)
    dot = rhythm.find("AugmentationDot")
    if dot is not None:
        long *= 2 - 0.5 ** int(dot.get("count") or 1)
    tuplet = rhythm.find("PrimaryTuplet")
    if tuplet is not None:
        long *= (int(tuplet.get("den") or tuplet.findtext("Den") or 1)
                 / int(tuplet.get("num") or tuplet.findtext("Num") or 1))
    return long


def _gpif_note(note):
    """(string, fret, flags, is the end of a tie) or None."""
    props = _properties(note)
    string, fret = _amount(props, "String", "String"), _amount(props, "Fret", "Fret")
    flags, pitch = {}, None
    if string is None or fret is None:
        pitch = _amount(props, "Midi", "Number")
        tone, octave = _amount(props, "Tone", "Step"), _amount(props, "Octave", "Number")
        if pitch is None and tone is not None and octave is not None:       # Guitar Pro 6
            pitch = 12 * octave + tone
        if pitch is None:
            return None
    for name, key in (("PalmMuted", "pm"), ("Muted", "mt"), ("Tapped", "tp"), ("HopoOrigin", "_next")):
        if name in props and props[name].find("Enable") is not None:
            flags[key] = True
    for name, key in (("Vibrato", "vb"), ("LetRing", "_ring"), ("Accent", "ac")):
        if note.find(name) is not None:
            flags[key] = True
    if "HarmonicType" in props or "Harmonic" in props:
        kind = _text(props.get("HarmonicType"), "HType")
        flags["hm" if kind in ("", "Natural") else "hp"] = True
    slide = int(_amount(props, "Slide", "Flags") or 0)
    if slide & 3:
        flags["_slide"] = True
    elif slide & 12 and fret is not None:
        flags["slu"] = max(0, int(fret) - 5) if slide & 4 else min(24, int(fret) + 5)
    if "Bended" in props:
        get = lambda name, usual: usual if _amount(props, name) is None else _amount(props, name)
        first, last = get("BendOriginValue", 0), get("BendDestinationValue", 0)
        points = [(get("BendOriginOffset", 0), first)]
        if _amount(props, "BendMiddleValue") is not None:
            points += [(get("BendMiddleOffset1", 50), get("BendMiddleValue", 0)),
                       (get("BendMiddleOffset2", 50), get("BendMiddleValue", 0))]
        points.append((get("BendDestinationOffset", 100), last))
        flags["_bend"] = sorted((x / 100, y / 50) for x, y in points)      # 100 is a whole step
    tie = note.find("Tie")
    tied = tie is not None and tie.get("destination") == "true"
    return (None if string is None else int(string), None if fret is None else int(fret),
            flags, tied, pitch)


def _read_gpif(path):
    root = _gpif(path)
    about = root.find("Score")
    score = Score(_text(about, "Title"), _text(about, "Artist") or _text(about, "Words"),
                  _text(about, "Album"))
    written = []
    for master in root.findall("MasterBars/MasterBar"):
        top, _, bottom = (_text(master, "Time") or "4/4").partition("/")
        top, bottom = int(top), int(bottom or 4)
        repeat = master.find("Repeat")
        closes = repeat is not None and repeat.get("end") == "true"
        target = _direction(master.findtext("Directions/Target"))
        score.bars.append(Bar(
            top * 4 / bottom, top, bottom,
            _text(master, "Section/Text") or _text(master, "Section/Letter"),
            repeat is not None and repeat.get("start") == "true",
            max(2, int(repeat.get("count") or 2)) if closes else 0,
            frozenset(int(x) for x in _text(master, "AlternateEndings").split()),
            {"segnosegno": "segno", "doublecoda": "coda"}.get(target, target),
            _direction(master.findtext("Directions/Jump"))))
        written.append(_text(master, "Bars").split())
    bars, voices, beats, notes, rhythms = (
        _by_id(root, x) for x in ("Bars", "Voices", "Beats", "Notes", "Rhythms"))
    long = {key: _gpif_rhythm(x) for key, x in rhythms.items()}
    column = 0
    for source in root.findall("Tracks/Track"):
        staves = source.findall("Staves/Staff") or [source]
        general = source.find("GeneralMidi")
        channel = _text(source, "MidiConnection/PrimaryChannel") or _text(source, "GeneralMidi/PrimaryChannel")
        drums = (_text(source, "InstrumentSet/Type") == "drumKit" or channel == "9"
                 or general is not None and general.get("table") == "Percussion")
        program = (_text(source, "Sounds/Sound/MIDI/Program") or _text(source, "GeneralMidi/Program")
                   or "-1")
        for staff in staves:
            props = {**_properties(source), **_properties(staff)}
            tuning = [int(x) for x in _text(props.get("Tuning"), "Pitches").split()]
            track = Track(_text(source, "Name"), int(float(program)), drums, tuning or None,
                          int(_amount(props, "CapoFret", "Fret") or 0))
            for bar, ids in zip(score.bars, written):
                found = []
                inside = bars.get(ids[column]) if column < len(ids) else None
                for voice in _text(inside, "Voices").split() if inside is not None else ():
                    at, grace = 0.0, []
                    for number in _text(voices.get(voice), "Beats").split():
                        beat = beats.get(number)
                        if beat is None:
                            continue
                        ref = beat.find("Rhythm")
                        d = long.get(ref.get("ref"), 1) if ref is not None else 1
                        hand = _properties(beat)
                        here = []
                        for key in _text(beat, "Notes").split():
                            got = _gpif_note(notes[key]) if key in notes else None
                            if not got:
                                if drums and key in notes:
                                    here.append({"q": at, "d": d, "s": 0, "f": 0, "fx": {}})
                                continue
                            string, fret, flags, tied, pitch = got
                            for name, flag in (("Slapped", "slp"), ("Popped", "plk")):
                                if name in hand:
                                    flags[flag] = True
                            if beat.find("Tremolo") is not None:
                                flags["tr"] = True
                            n = {"q": at, "d": d, "s": string, "f": fret, "fx": flags, "tie": tied}
                            if string is None:
                                n["p"] = int(pitch)
                            here.append(n)
                        if beat.find("GraceNotes") is not None:
                            grace.append(here)
                            continue
                        for back, group in enumerate(reversed(grace), 1):
                            found += [dict(n, q=at - 0.125 * back, d=0.125) for n in group]
                        grace = []
                        found += here
                        at += d
                track.bars.append(_inside(found, bar))
            score.tracks.append(track)
            column += 1
    return score


# ----------------------------------------------------------------------- MIDI
def _read_midi(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    at = raw.find(b"MThd")
    if at < 0:
        raise ValueError("this is not a MIDI file")
    size, _form, _count, unit = struct.unpack_from(">IHHH", raw, at + 4)
    if unit & 0x8000 or not unit:
        raise ValueError("this MIDI file is timed in film frames, not beats")
    at += 8 + size
    signs, tracks, found, end = {}, [], {}, 0
    marks = []
    while at + 8 <= len(raw):
        name, size = raw[at:at + 4], struct.unpack_from(">I", raw, at + 4)[0]
        body, at = raw[at + 8:at + 8 + size], at + 8 + size
        if name != b"MTrk":
            continue
        tick, i, status, title = 0, 0, 0, ""
        programs, sounding, here = {}, {}, {}

        def number():
            nonlocal i
            value = 0
            while True:
                byte = body[i]
                i += 1
                value = value << 7 | byte & 127
                if byte < 128:
                    return value

        try:
            while i < len(body):
                tick += number()
                if body[i] >= 128:
                    status = body[i]
                    i += 1
                if status == 0xFF:
                    what, i = body[i], i + 1
                    size = number()
                    data, i = body[i:i + size], i + size
                    if what == 3 and not title:
                        title = _plain(data)
                    elif what == 0x58 and size >= 2 and data[0]:
                        signs[tick] = data[0], 2 ** data[1]
                    elif what == 6:
                        marks.append((tick, _plain(data)))
                elif status in (0xF0, 0xF7):
                    size = number()
                    i += size
                else:
                    channel, what = status & 15, status >> 4
                    first = body[i]
                    second = body[i + 1] if what not in (12, 13) else 0
                    i += 1 if what in (12, 13) else 2
                    if what == 12:
                        programs.setdefault(channel, first)
                    elif what == 9 and second:
                        sounding.setdefault((channel, first), []).append(tick)
                    elif what in (8, 9) and sounding.get((channel, first)):
                        start = sounding[channel, first].pop(0)
                        here.setdefault(channel, []).append((start, tick, first))
        except IndexError:
            pass                        # cut off: keep what was read
        if re.match(r"(PART |T1 GEMS|BEAT$|EVENTS$)", title):
            raise ValueError("this is a Clone Hero or Rock Band chart. Choose it on the other side")
        end = max(end, tick)
        for channel, notes in sorted(here.items()):
            tracks.append((title, channel, programs.get(channel, -1), sorted(notes)))
    score = Score()
    for _title, channel, program, _notes in tracks:     # a program may be set in another track
        if program >= 0:
            found.setdefault(channel, program)
    signs.setdefault(0, (4, 4))
    order, starts, tick = sorted(signs), [], 0
    while tick < end + 1:
        sign = signs[max(x for x in order if x <= tick)]
        length = sign[0] * 4 / sign[1]
        later = [x for x in order if x > tick]
        stop = tick + length * unit
        if later and later[0] < stop:
            stop, length = later[0], (later[0] - tick) / unit
        starts.append(tick / unit)
        score.bars.append(Bar(length, *sign))
        tick = stop
    for tick, text in marks:
        k = int(np.searchsorted(starts, tick / unit + 1e-6)) - 1
        if 0 <= k < len(starts):
            score.bars[k].section = score.bars[k].section or text
    for title, channel, program, notes in tracks:
        track = Track(title, program if program >= 0 else found.get(channel, -1), channel == 9)
        track.bars = [[] for _ in score.bars]
        for start, stop, pitch in notes:
            q = start / unit
            k = int(np.searchsorted(starts, q + 1e-6)) - 1
            track.bars[k].append({"q": q - starts[k], "d": (stop - start) / unit, "p": pitch,
                                  "s": None, "f": None, "fx": {}})
        score.tracks.append(track)
    return score


# ------------------------------------------------------------------- MusicXML
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _sheet(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            try:
                name = ET.fromstring(zf.read("META-INF/container.xml")).find(
                    ".//{*}rootfile").get("full-path")
            except (KeyError, AttributeError):
                name = next(n for n in zf.namelist()
                            if n.lower().endswith((".xml", ".musicxml")) and "META-INF" not in n)
            if zf.getinfo(name).file_size > _LIMIT:
                raise ValueError("the file is damaged")
            raw = zf.read(name)
    root = ET.fromstring(raw)
    if not root.tag.endswith("score-partwise"):
        raise ValueError("this is not a MusicXML score")
    return root


def _sheet_name(root):
    people = {c.get("type"): (c.text or "").strip() for c in root.findall("identification/creator")}
    return (_text(root, "work/work-title") or _text(root, "movement-title"),
            people.get("artist") or people.get("composer") or "")


def _pitch_of(element, prefix=""):
    return (int(_text(element, prefix + "octave")) * 12 + 12 + _STEPS[_text(element, prefix + "step")]
            + int(float(_text(element, prefix + "alter") or 0)))


def _read_sheet(path):
    root = _sheet(path)
    title, artist = _sheet_name(root)
    score = Score(title, artist)
    about = {p.get("id"): p for p in root.findall("part-list/score-part")}
    for part in root.findall("part"):
        info = about.get(part.get("id"))
        program = _text(info, "midi-instrument/midi-program")
        track = Track(_text(info, "part-name"), int(program) - 1 if program else -1,
                      _text(info, "midi-instrument/midi-channel") == "10")
        unit, sign, shift = 1.0, (4, 4), 0
        for number, measure in enumerate(part.findall("measure")):
            at, last, longest, notes = 0.0, 0.0, 0.0, []
            bar = Bar()
            for x in measure:
                if x.tag == "attributes":
                    unit = float(x.findtext("divisions") or unit)
                    if x.find("time/beats") is not None:
                        sign = (sum(int(n) for n in _text(x, "time/beats").split("+")),
                                int(_text(x, "time/beat-type")))
                    move = x.find("transpose")
                    if move is not None:
                        shift = int(float(_text(move, "chromatic") or 0)) + 12 * int(
                            _text(move, "octave-change") or 0)
                    tuned = [(int(n.get("line") or 0), _pitch_of(n, "tuning-"))
                             for n in x.findall("staff-details/staff-tuning")]
                    if len(tuned) >= 4:
                        track.strings = [p for _line, p in sorted(tuned)]
                        track.capo = int(_text(x, "staff-details/capo") or 0)
                elif x.tag in ("backup", "forward"):
                    move = float(x.findtext("duration") or 0) / unit
                    at = max(0.0, at - move) if x.tag == "backup" else at + move
                elif x.tag == "barline":
                    repeat, ending = x.find("repeat"), x.find("ending")
                    if repeat is not None and repeat.get("direction") == "forward":
                        bar.opens = True
                    elif repeat is not None:
                        bar.plays = max(2, int(repeat.get("times") or 2))
                    if ending is not None:
                        bar.endings = frozenset(map(int, re.findall(r"\d+", ending.get("number") or "")))
                        bar.section = bar.section or ""
                elif x.tag == "direction":
                    bar.section = bar.section or _text(x, "direction-type/rehearsal")
                    sound = x.find("sound")
                    if sound is not None:
                        for name, what in (("segno", "segno"), ("coda", "coda"), ("fine", "fine")):
                            if sound.get(name):
                                bar.target = what
                        for name, what in (("dacapo", "dacapo"), ("dalsegno", "dasegno"),
                                           ("tocoda", "dacoda")):
                            if sound.get(name):
                                bar.jump = what
                elif x.tag == "note":
                    d = float(x.findtext("duration") or 0) / unit
                    start = last if x.find("chord") is not None else at
                    last = start
                    if x.find("chord") is None:
                        at += d
                    longest = max(longest, at)
                    if x.find("rest") is not None or x.find("cue") is not None:
                        continue
                    if x.find("unpitched") is not None:
                        notes.append({"q": start, "d": d, "s": 0, "f": 0, "fx": {}})
                        track.drums = True
                        continue
                    hand, flags = x.find("notations/technical"), {}
                    n = {"q": start, "d": d or 0.125, "s": None, "f": None, "fx": flags,
                         "p": _pitch_of(x, "pitch/") + shift,
                         "tie": any(t.get("type") == "stop" for t in x.findall("tie"))}
                    if x.find("grace") is not None:
                        n["q"] -= 0.125
                    if hand is not None:
                        if hand.find("string") is not None and hand.find("fret") is not None:
                            n["_string"], n["f"] = int(_text(hand, "string")), int(_text(hand, "fret"))
                        for name in ("hammer-on", "pull-off"):
                            if any(h.get("type") == "start" for h in hand.findall(name)):
                                flags["_next"] = True
                        if hand.find("harmonic") is not None:
                            flags["hm"] = True
                        if hand.find("tap") is not None:
                            flags["tp"] = True
                        bend = _text(hand, "bend/bend-alter")
                        if bend:
                            flags["_bend"] = [(0.0, 0.0), (0.5, abs(float(bend)))]
                    if any(s.get("type") == "start" for s in x.findall("notations/slide")
                           + x.findall("notations/glissando")):
                        flags["_slide"] = True
                    notes.append(n)
            bar.beats, bar.unit = sign
            full = sign[0] * 4 / sign[1]
            # A pick-up bar is shorter than its time signature says.
            bar.length = longest if measure.get("implicit") == "yes" and longest else full
            if number >= len(score.bars):
                score.bars.append(bar)
            else:                       # repeats may be written in any one part
                kept = score.bars[number]
                kept.opens, kept.plays = kept.opens or bar.opens, kept.plays or bar.plays
                kept.endings = kept.endings or bar.endings
                kept.section = kept.section or bar.section
                kept.target, kept.jump = kept.target or bar.target, kept.jump or bar.jump
            track.bars.append(_inside(notes, bar))
        score.tracks.append(track)
    _spread_endings(root, score)
    for track in score.tracks:
        high = max((n["_string"] for bar in track.bars for n in bar if "_string" in n), default=0)
        if not track.strings and high:
            low = [n["p"] for bar in track.bars for n in bar if "p" in n]
            bass = high <= 5 and low and np.median(low) < 48
            track.strings = [23, *BASS][-high:] if bass else ([35, *GUITAR][-max(6, high):])
        for bar in track.bars:
            for n in bar:
                if "_string" in n:
                    n["s"] = len(track.strings) - n.pop("_string")
    return score


def _spread_endings(root, score):
    """An ending is only marked on its first and last bars."""
    part = root.find("part")
    current = frozenset()
    for bar, measure in zip(score.bars, part.findall("measure") if part is not None else ()):
        kinds = [e.get("type") for e in measure.findall("barline/ending")]
        if "start" in kinds:
            current = bar.endings
        bar.endings = bar.endings or current
        if "stop" in kinds or "discontinue" in kinds:
            current = frozenset()


# ------------------------------------------------------------------- playing it
def play_order(bars):
    """The bars in the order they are played: repeats, endings, D.C., D.S., Coda."""
    out, i, start, turn, jumped, heading = [], 0, 0, 1, False, ""
    limit = {}
    for k, bar in enumerate(bars):      # the highest ending number in each run
        if bar.endings:
            j = k
            while j < len(bars) and bars[j].endings:
                j += 1
            limit[k] = max(max(b.endings) for b in bars[k:j])
    used = set()
    ended = False
    while i < len(bars) and len(out) < 5000:
        bar = bars[i]
        if bar.opens and start != i or ended and not bar.endings:
            start, turn = i, 1
        ended = False
        if bar.endings and not jumped and turn not in bar.endings:
            i += 1
            continue
        if bar.endings and jumped and max(bar.endings) < limit[i]:
            i += 1                      # after a jump only the last ending is played
            continue
        out.append(i)
        if jumped and heading == "fine" and bar.target == "fine":
            break
        if jumped and heading == "coda" and bar.jump.startswith("dacoda"):
            coda = [k for k in range(len(bars)) if bars[k].target == "coda"]
            if coda:
                i, heading = coda[-1], ""
                continue
        if bar.plays and not jumped and turn < max(bar.plays, limit.get(i, 0)):
            turn, i = turn + 1, start
            continue
        if bar.jump.startswith(("dacapo", "dasegno")) and i not in used:
            used.add(i)
            jumped, heading = True, "coda" if "coda" in bar.jump else "fine" if "fine" in bar.jump else ""
            if not heading:             # MusicXML does not say; the signs do
                heading = ("coda" if any(b.jump == "dacoda" for b in bars)
                           else "fine" if any(b.target == "fine" for b in bars) else "")
            signs = [k for k in range(len(bars)) if bars[k].target == "segno"]
            i = signs[0] if "segno" in bar.jump and signs else 0
            continue
        if bar.endings and turn == limit[i] or bar.plays:
            ended = True
        i += 1
    return out


def _play(score):
    at, score.played = 0.0, []
    for number in play_order(score.bars):
        score.played.append((number, at))
        at += score.bars[number].length
    for track in score.tracks:
        notes, last, waiting = [], {}, {}
        for place, (number, start) in enumerate(score.played):
            for n in sorted(track.bars[number] if number < len(track.bars) else (),
                            key=lambda n: (n["q"], n.get("s") or 0)):
                key = n["s"] if n.get("s") is not None else ("pitch", n.get("p"))
                n = dict(n, q=start + n["q"], bar=place, fx=dict(n["fx"]))
                before = last.get(key)
                if n.pop("tie", False) and before and n["q"] - before["q"] - before["d"] < 0.3:
                    before["d"] = n["q"] + n["d"] - before["q"]
                    for flag in ("_next", "_slide", "slu", "_bend", "vb"):
                        if flag in n["fx"]:
                            before["fx"].setdefault(flag, n["fx"][flag])
                    continue
                if n["q"] < 0:
                    continue
                if before and before["fx"].pop("_ring", False):
                    before["d"] = max(before["d"], min(n["q"] - before["q"], before["d"] + 4))
                last[key] = n
                notes.append(n)
        track.notes = notes


_WORDS = (("vocals", r"vocal|voice|vox|sing|lyric|melody|choir|\bmel\b"),
          ("drums", r"drum|percussion"), ("bass", r"\bbass|bass\b|\bbajo"),
          ("keys", r"piano|keys|keyboard|organ|synth|rhodes|clav"),
          ("guitar", r"guit|gtr|\blead\b|rhythm|solo|acoustic|distort"))


def _sort_tracks(score):
    for t in score.tracks:
        name = t.name.lower()
        said = next((role for role, words in _WORDS if re.search(words, name)), "")
        if t.drums:
            t.role = "drums"
        elif t.strings and said in ("vocals", "guitar", "bass"):
            t.role = "bass" if said == "guitar" and max(t.strings) < 50 else said
        elif 0 <= t.program < 128:
            t.role = ("keys" if t.program < 24 or 80 <= t.program < 96 and said == "keys"
                      else "guitar" if t.program < 32 else "bass" if t.program < 40
                      else said if said in ("guitar", "bass", "keys") else "other")
            if said == "vocals":
                t.role = said
        else:
            t.role = said if said != "drums" else "other"
        if t.role == "" and t.strings:
            t.role = "bass" if max(t.strings) < 50 else "guitar"
        if t.role == "" and len(score.tracks) == 1:
            t.role = "keys"


_GUITARS = ("Nylon guitar", "Acoustic guitar", "Jazz guitar", "Clean guitar", "Muted guitar",
            "Overdriven guitar", "Distorted guitar", "Guitar harmonics")


def _tidy_midi(score):
    """MIDI files split a part over several tracks, double it for a fuller sound,
    and put credits where the names go."""
    kept, head = [], None
    for t in score.tracks:
        if t.role not in ("guitar", "bass", "keys"):
            kept.append(t)
            head = None
            continue
        # A name of only ditto marks carries on the track above.
        ditto = head if t.name.strip() and not re.search(r"\w", t.name) else None
        if ditto and ditto.role == t.role:
            near = {}
            for n in ditto.notes:
                near.setdefault(n["p"], []).append(n["q"])
            new = [n for n in t.notes
                   if not any(abs(n["q"] - q) < 0.5 for q in near.get(n["p"], ()))]
            ditto.notes = sorted(ditto.notes + new, key=lambda n: n["q"])
            continue
        head = t
        mine = {(round(n["q"], 1), n["p"]) for n in t.notes}
        if any(k.role == t.role and len(k.notes) >= len(t.notes)
               and len(mine & {(round(n["q"], 1), n["p"]) for n in k.notes}) >= 0.95 * len(mine)
               for k in kept):
            continue                    # nothing in it that another part lacks
        kept.append(t)
    score.tracks = kept
    shared = {t.name for t in kept for k in kept if k is not t and k.name == t.name
              and k.role != t.role}
    for t in kept:
        if t.name in shared or len(t.name) > 30 or not re.search(r"\w", t.name):
            t.name = (_GUITARS[t.program - 24] if t.role == "guitar" and 24 <= t.program < 32
                      else t.role.capitalize())


def read(path):
    """The score in a file, in playing order."""
    kind = os.path.splitext(path)[1].lower()
    reader = (_read_gpif if kind in (".gp", ".gpx") else _read_gp5 if kind in GUITAR_PRO
              else _read_midi if kind in MIDI else _read_sheet)
    try:
        score = reader(path)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"the file could not be read ({type(exc).__name__}: {exc})") from exc
    score.kind = kind_of(path)
    _play(score)
    score.tracks = [t for t in score.tracks if t.notes]
    _sort_tracks(score)
    if kind in MIDI:
        _tidy_midi(score)
    if not any(t.role in ("guitar", "bass", "keys") for t in score.tracks):
        raise ValueError("it has no guitar, bass or keys part")
    for track in score.tracks:
        if track.role in ("guitar", "bass"):
            _finger(track)
    score.tracks = [t for t in score.tracks if t.notes]
    return score


# -------------------------------------------------------------------- fingering
def _finger(track):
    """Choose strings and frets for notes that only say their pitch."""
    notes = [n for n in track.notes if n.get("s") is None and "p" in n]
    if not notes:
        return
    if not track.strings:
        track.strings = list(BASS if track.role == "bass" else GUITAR)
        low = min(n["p"] for n in notes)
        under = track.strings[0] - low
        if under == 2:
            track.strings[0] -= 2                       # Drop D
        elif 0 < under <= 5:
            track.strings = [s - under for s in track.strings]
        elif under > 5 and track.role == "bass":        # written for five strings
            track.strings = [23, *BASS]
        elif under > 5:
            track.strings = [35, *GUITAR]
    open_, groups = track.strings, {}
    for n in notes:
        groups.setdefault(round(n["q"], 3), []).append(n)
    places = range(0, 20)           # the fret the first finger is at, less one
    cost, trail = {p: 0.3 * p for p in places}, []
    for q in sorted(groups):
        group = sorted({n["p"] for n in groups[q]})
        options = {}
        for p in places:
            used, shape, price = set(), {}, 0.0
            for pitch in group:
                best = None
                for s, base in enumerate(open_):
                    fret = pitch - base
                    if s in used or not (fret == 0 or p < fret <= p + 4) or fret > 24:
                        continue
                    worth = (0.2 if fret == 0 else 0.0) + (0.6 if fret == p + 4 else 0.0) + 0.01 * s
                    if best is None or worth < best[0]:
                        best = worth, s, fret
                if best is None:
                    price += 30.0               # a note this hand position cannot reach
                    continue
                used.add(best[1])
                shape[pitch] = best[1:]
                price += best[0]
            options[p] = price + 0.05 * p, shape
        new, back = {}, {}
        for p, (price, _shape) in options.items():
            came = min(places, key=lambda o: cost[o] + (0.5 + 0.25 * abs(o - p) if o != p else 0))
            new[p] = cost[came] + (0.5 + 0.25 * abs(came - p) if came != p else 0) + price
            back[p] = came
        cost = new
        trail.append((q, options, back))
    p = min(cost, key=cost.get)
    for q, options, back in reversed(trail):
        shape = options[p][1]
        for n in groups[q]:
            n["s"], n["f"] = shape.get(n["p"], (None, None))
        p = back[p]
    seen, kept = set(), []
    for n in track.notes:
        key = round(n["q"], 3), n.get("s")
        if n.get("s") is not None and key not in seen:
            seen.add(key)
            kept.append(n)
    track.notes = kept


# ------------------------------------------------- finding it on the recording
_CELLS = 12             # to a quarter note


def _cells(times):
    return np.unique(np.round(np.asarray(times, dtype=float) * _CELLS).astype(int))


def place_on_chart(score, chart):
    """Where each played bar falls on the Clone Hero chart.

    chart: {"guitar": [onset lists], "bass": [...], "drums": [...], "keys": [...]},
    in the chart's quarter notes. Returns (speed, [shift of each bar], agreement)
    with chart place = speed * place + shift, or None.

    Every bar is compared at every shift; then the cheapest walk through the song
    is taken, where changing the shift (a section one of them lacks) costs more
    than a few badly fitting bars."""
    best = None
    for speed in (1.0, 2.0, 0.5):
        got = _place(score, chart, speed)
        if got and (best is None or got[1] > best[2] + 0.03):
            best = speed, got[0], got[1]
    return best


def _place(score, chart, speed):
    step = _CELLS // 2                                  # shifts in half beats
    ends = [max(x) for part in chart.values() for x in part if len(x)]
    if not ends:
        return None
    size = int(max(ends) * _CELLS) + 1
    bars = len(score.played)
    starts = np.array([q for _n, q in score.played]) * speed
    lengths = np.array([score.bars[n].length for n, _q in score.played]) * speed
    total = float(starts[-1] + lengths[-1])
    shifts = np.arange(-int(max(total, 64) * 0.5) * 2, int(size / _CELLS * 0.5 + 32) * 2) / 2
    pad = int((max(abs(shifts[0]), shifts[-1]) + total + 8) * _CELLS)
    kinds = []
    for role in ("guitar", "bass", "drums", "keys"):
        mine = [t for t in score.tracks if t.role == role]
        theirs = [x for x in chart.get(role, ()) if len(x) >= 20]
        scores = []
        for theirs_times in theirs:
            cells = _cells(theirs_times)
            line = np.zeros(size + 2 * pad, dtype=np.float32)
            line[cells + pad] = 1
            count = np.concatenate([[0], np.cumsum(line)])
            near = np.maximum(line, np.maximum(np.roll(line, 1), np.roll(line, -1)))
            for track in mine:
                table = np.full((bars, len(shifts)), np.nan, dtype=np.float32)
                by_bar = {}
                for n in track.notes:
                    by_bar.setdefault(n["bar"], set()).add(int(round(n["q"] * speed * _CELLS)))
                move = (shifts * _CELLS).astype(int) + pad
                for b in range(bars):
                    places = np.array(sorted(by_bar.get(b, ())), dtype=int)
                    left = int(round(starts[b] * _CELLS)) + move
                    right = left + int(round(lengths[b] * _CELLS))
                    there = count[right] - count[left]
                    if len(places):
                        hits = near[places[:, None] + move[None, :]].sum(0)
                        table[b] = np.minimum(1.0, 2 * hits / (len(places) + there))
                    else:       # silence should meet silence, but it proves little
                        table[b] = np.where(there > 0, 0.0, np.nan)
                scores.append(table)
        if scores:
            # Several guitars against one chart: the one it was charted from fits best.
            whole = [np.nanmean(np.nan_to_num(t, nan=0.0), axis=0).max() for t in scores]
            keep = [t for t, w in zip(scores, whole) if w >= max(whole) - 0.1]
            kinds.append(np.fmax.reduce(keep))
    if not kinds:
        return None
    with np.errstate(all="ignore"):
        stack = np.stack(kinds)
        known = ~np.isnan(stack)
        fit = np.where(known.any(0), np.nansum(stack, 0) / np.maximum(1, known.sum(0)), 0.4)
    # The walk.
    change = 3.0
    usual = float(np.median(lengths))
    far = 0.3 * shifts / usual          # and every bar jumped over costs a little
    value, back = fit[0].copy(), np.zeros(fit.shape, dtype=np.int32)
    here = np.arange(len(shifts))
    for b in range(1, bars):
        up, down = value + far, value - far
        low, high = np.maximum.accumulate(up), np.maximum.accumulate(down[::-1])[::-1]
        from_low = np.maximum.accumulate(np.where(up >= low, here, 0))
        from_high = np.minimum.accumulate(np.where(down >= high, here, len(here))[::-1])[::-1]
        left, right = low - far, high + far
        jump = np.maximum(left, right) - change
        back[b] = np.where(value >= jump, here, np.where(left >= right, from_low, from_high))
        value = np.maximum(value, jump) + fit[b]
    path = np.zeros(bars, dtype=int)
    path[-1] = int(value.argmax())
    for b in range(bars - 1, 0, -1):
        path[b - 1] = back[b, path[b]]
    full = [b for b in range(bars) if known.any(0)[b, path[b]]]
    agreement = float(np.mean([fit[b, path[b]] for b in full])) if full else 0.0
    # Bars that would be played over one another count as not fitting.
    begins = starts + shifts[path]
    after = np.append(np.minimum.accumulate(begins[::-1])[::-1][1:], np.inf)
    shown = np.clip((after - begins) / lengths, 0, 1)
    inside = begins + lengths > 0
    return shifts[path].tolist(), agreement * float(np.mean(shown * inside))


# ------------------------------------------------------------------- writing it
def _standard(strings, bass):
    if bass:
        usual = [23, 28, 33, 38, 43, 48]
        return (usual[1:5] if len(strings) <= 4 else
                usual[1:] if len(strings) == 5 and strings[-1] >= 46 else usual[:len(strings)])
    return [30, 35, *GUITAR][-len(strings):] if len(strings) >= 6 else GUITAR[:len(strings)]


def _round(x):
    return round(float(x), 3)


def _wire_notes(track, score, when, ends):
    """FeedPak notes. ``when`` turns a played place into seconds; ``ends`` is where
    each bar has to stop because the next one starts there."""
    out, later = [], {}
    shown = [n for n in track.notes if n["q"] < ends[n["bar"]] - 1e-6]
    for n in reversed(shown):           # so that each note knows the one after it
        n["_after"] = later.get(n["s"])
        later[n["s"]] = n
    hammered = set()
    for n in shown:
        t, fx, after = when(n["q"], n["bar"]), n["fx"], n["_after"]
        if t < 0:
            continue
        note = {"t": _round(t), "s": n["s"], "f": n["f"]}
        finish = when(min(n["q"] + n["d"], ends[n["bar"]]), n["bar"])
        if after:
            finish = min(finish, when(after["q"], after["bar"]))
        note.update({k: v for k, v in fx.items() if not k.startswith("_")})
        if id(n) in hammered and after is not n:
            note[n["_how"]] = True
        held = n["d"] >= 1.0 or any(k in fx for k in ("_bend", "_slide", "slu", "vb", "tr", "_ring"))
        if held and finish - t > 0.06 and not fx.get("mt"):
            note["sus"] = _round(finish - t - (0 if "_slide" in fx else 0.03))
        joins = after and after["q"] - n["q"] - n["d"] < 0.3
        if "_slide" in fx and joins and after["f"] != n["f"]:
            note["sl"], note["ln"] = after["f"], True
        if "_next" in fx and joins and after["f"] != n["f"]:
            after["_how"] = "ho" if after["f"] > n["f"] else "po"
            hammered.add(id(after))
        if "_bend" in fx and max(y for _x, y in fx["_bend"]) > 0:
            note["bn"] = _round(max(y for _x, y in fx["_bend"]))
            note["bnv"] = [{"t": _round(x * max(0.0, finish - t)), "v": _round(y)} for x, y in fx["_bend"]]
        out.append(note)
    return out


def arrangements(score, when, ends, beats):
    """[(manifest entry, arrangement)] for every guitar, bass and keys part."""
    from clonepack.ch2fp import _arrangement
    found, names = [], set()
    guitars = [t for t in score.tracks if t.role == "guitar"]
    wanted = {}
    for name, words in (("Lead", r"lead|solo"), ("Rhythm", r"rhythm|rhy|acoustic")):
        wanted[name] = next((t for t in guitars if re.search(words, t.name, re.I)
                             and t not in wanted.values()), None)
    for name in ("Lead", "Rhythm"):
        if wanted[name] is None:
            wanted[name] = next((t for t in guitars if t not in wanted.values()), None)
    titles = {id(t): name for name, t in wanted.items() if t is not None}
    basses = [t for t in score.tracks if t.role == "bass"]
    if basses:
        titles[id(basses[0])] = "Bass"
    keys = {}
    for t in score.tracks:
        if t.role == "keys":            # the two hands are often separate tracks
            hand = re.sub(r"\W*(\b(left|right|lh|rh|l\.h\.|r\.h\.)\b|\b[12]\b)\W*", " ", t.name,
                          flags=re.I).strip().lower()
            keys.setdefault(hand, []).append(t)
    parts = [(t, [t]) for t in guitars + basses] + [(group[0], group) for group in keys.values()]
    for track, group in parts:
        title = titles.get(id(track)) or track.name.strip() or track.role.title()
        if track.role == "keys" and "Keys" not in names:
            title = "Keys"
        base, number = title, 2
        while title in names:
            title, number = f"{base} {number}", number + 1
        names.add(title)
        if track.role == "keys":
            tuning, kind, notes, seen = _KEY_TUNING, "piano", [], set()
            for n in sorted((n for t in group for n in t.notes), key=lambda n: n["q"]):
                pitch = n.get("p")
                if pitch is None:
                    pitch = track.strings[n["s"]] + n["f"] + track.capo if track.strings else None
                if pitch is None or n["q"] >= ends[n["bar"]] - 1e-6 or when(n["q"], n["bar"]) < 0:
                    continue
                pitch = max(24, pitch)
                t = _round(when(n["q"], n["bar"]))
                if (t, pitch) in seen:
                    continue
                seen.add((t, pitch))
                s = max(i for i, b in enumerate(_KEY_BASES) if b <= pitch)
                note = {"t": t, "s": s, "f": pitch - _KEY_BASES[s]}
                if n["d"] >= 0.5:
                    note["sus"] = _round(max(0.0, when(min(n["q"] + n["d"], ends[n["bar"]]), n["bar"]) - t - 0.03))
                notes.append(note)
            arr = _arrangement(title, tuning, {3: notes}, list, beats)
        else:
            usual = _standard(track.strings, track.role == "bass")
            tuning = [a - b for a, b in zip(track.strings, usual)]
            tuning += [0] * (6 - len(tuning)) if len(tuning) == 4 else []
            kind = track.role
            arr = _arrangement(title, tuning, {3: _wire_notes(track, score, when, ends)}, list,
                               beats, chordify=True)
            arr["capo"] = track.capo
        if not arr["notes"] and not arr["chords"]:
            continue
        part = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "part"
        while any(part == e["id"] for e, _a in found):
            part += "_2"
        found.append(({"id": part, "name": title, "file": f"arrangements/{part}.json",
                       "tuning": tuning, "capo": track.capo if kind != "piano" else 0, "type": kind}, arr))
    return found
