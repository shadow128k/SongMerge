"""Read Rock Band and Guitar Hero songs through Onyx.

Onyx (https://github.com/mtolly/onyx) is a separate GPL program that is run, not
bundled. Names are read first (straight from a Rock Band Xbox 360 file or song
folder, by asking Onyx for anything else) so a library can be matched without
converting it; only a matched song is turned into a Clone Hero folder.
"""

import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

_BLOCK = 0x1000
_MAX_DTA = 32 * 1024 * 1024
# Never worth opening: a song file has no extension, or an odd one.
_OTHER_FILES = {
    ".ogg", ".opus", ".mp3", ".wav", ".flac", ".mid", ".chart", ".ini", ".png",
    ".jpg", ".jpeg", ".mp4", ".webm", ".avi", ".txt", ".zip", ".rar", ".7z",
    ".exe", ".dll", ".psarc", ".feedpak", ".sng", ".pdf", ".json",
}
# The file Onyx opens on a game disc that was copied to a folder.
_DISC_FILES = {"main.hdr", "main_xbox.hdr", "main_ps3.hdr", "datap.hed", "default.xex"}
# Where an Xbox 360 disc image names itself, by disc layout.
_XBOX_MARKS = (0x10000, 0x2090000, 0xFDA0000, 0x18310000)
_BIG = 512 * 1024 * 1024
_RB4 = ".songdta_ps4"            # Rock Band 4, unpacked from a PlayStation 4


class RockBandSong:
    """One song inside a game file; ``index`` is its place among ``count``."""

    def __init__(self, path, index, artist, title, count=1, folder="", pro=None):
        self.path, self.index, self.count = path, index, count
        self.artist, self.title = artist, title
        self.folder = folder        # the song's own folder name, from songs.dta
        self.pro = pro              # has Pro Guitar or Pro Bass; None if not known

    def __str__(self):
        return f"{self.path} (song {self.index + 1})" if self.index else self.path


def find_onyx(app_directory):
    """Onyx beside the app, in a folder above it, or in Documents\\SongMerge."""
    here = Path(app_directory).resolve()
    places = [here, *list(here.parents)[:3], Path.home() / "Documents" / "SongMerge"]
    for place in places:
        for name in ("onyx/onyx.exe", "tools/onyx/onyx.exe"):
            if (place / name).is_file():
                return str(place / name)
    return None


def _is_game_disc(fh):
    fh.seek(0x8000)
    if fh.read(19)[1:] == b"CD001\x01\0PLAYSTATION"[:18]:
        return True
    for place in _XBOX_MARKS:
        fh.seek(place)
        if fh.read(20) == b"MICROSOFT*XBOX*MEDIA":
            return True
    return False


def is_song_file(path):
    name = os.path.basename(path).lower()
    kind = os.path.splitext(name)[1]
    if name == "songs.dta" or name in _DISC_FILES or kind == _RB4:
        return True
    if kind in _OTHER_FILES:
        return False
    try:
        with open(path, "rb") as fh:
            if kind == ".iso":
                return _is_game_disc(fh)
            start = fh.read(8)
            return (start[:4] in (b"CON ", b"LIVE", b"\x7fPKG")
                    or kind == ".wad" and start[4:6] in (b"Is", b"ib", b"Bk"))
    except OSError:
        return False


class NoSongList(ValueError):
    pass


def _dta_bytes(path):
    """songs/songs.dta out of an STFS package."""
    with open(path, "rb") as fh:
        head = fh.read(0x400)
        if len(head) < 0x400 or head[:4] not in (b"CON ", b"LIVE"):
            raise ValueError("not a Rock Band song file")
        start = (struct.unpack(">I", head[0x340:0x344])[0] + 0xFFF) & ~0xFFF
        shift = 0 if head[0x37B] & 1 else 1

        def position(block):        # hash tables sit between the data blocks
            place = block + ((block // 0xAA + 1) << shift)
            if block >= 0xAA:
                place += (block // 0x70E4 + 1) << shift
            if block >= 0x70E4:
                place += 1 << shift
            return place

        def read_block(block):
            fh.seek(start + position(block) * _BLOCK)
            return fh.read(_BLOCK)

        def next_block(block, copy):
            table = position(block - block % 0xAA) - (1 << shift) + copy
            fh.seek(start + table * _BLOCK + (block % 0xAA) * 24 + 21)
            return int.from_bytes(fh.read(3), "big")

        def read_chain(block, count, contiguous):
            if contiguous:
                return b"".join(read_block(block + step) for step in range(count))
            for copy in range(1 << shift):      # the table may be kept twice
                out, at = [], block
                while len(out) < count and at != 0xFFFFFF:
                    out.append(read_block(at))
                    at = next_block(at, copy)
                if len(out) == count and at == 0xFFFFFF:
                    return b"".join(out)
            raise ValueError("damaged Rock Band song file")

        count = struct.unpack("<H", head[0x37C:0x37E])[0]
        first = int.from_bytes(head[0x37E:0x381], "little")
        table = read_chain(first, count, True)
        entries = []
        for at in range(0, len(table), 64):
            entry = table[at:at + 64]
            if len(entry) < 64 or not entry[0x28] & 0x3F:
                break
            entries.append((entry[:entry[0x28] & 0x3F].decode("latin-1").lower(), entry))
        promised = sum(struct.unpack(">I", entry[0x34:0x38])[0]
                       for _name, entry in entries if not entry[0x28] & 0x80)
        if start + promised > os.path.getsize(path):    # a cut-off download still opens
            raise ValueError("the file is incomplete; download it again")
        for name, entry in entries:
            size = struct.unpack(">I", entry[0x34:0x38])[0]
            parent = struct.unpack(">h", entry[0x32:0x34])[0]
            if (name == "songs.dta" and 0 <= parent < len(entries)
                    and entries[parent][0] == "songs" and size <= _MAX_DTA):
                block = int.from_bytes(entry[0x2F:0x32], "little")
                data = read_chain(block, -(-size // _BLOCK), bool(entry[0x28] & 0x40))
                return data[:size]
    raise NoSongList("no Rock Band song list inside")


_TOKEN = re.compile(r';[^\n]*|"([^"]*)"|\'([^\']*)\'|([()])|([^\s()"\';]+)')


def _parse_dta(text):
    root = []
    stack = [root]
    for match in _TOKEN.finditer(text):
        if match.group(0).startswith(";"):
            continue
        if match.group(3) == "(":
            stack[-1].append([])
            stack.append(stack[-1][-1])
        elif match.group(3) == ")":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].append(next(g for g in match.group(1, 2, 4) if g is not None))
    return root


def read_songs(path, onyx=None):
    """Every song in the file. ``onyx`` is needed for all but Rock Band's own
    Xbox 360 files and song folders."""
    if path.lower().endswith(_RB4):
        return _read_rb4(path)
    if os.path.basename(path).lower() == "songs.dta":
        with open(path, "rb") as fh:
            raw = fh.read(_MAX_DTA)
    else:
        with open(path, "rb") as fh:
            xbox = fh.read(4) in (b"CON ", b"LIVE")
        try:
            raw = _dta_bytes(path) if xbox else None
        except NoSongList:          # a Guitar Hero download
            raw = None
        if raw is None:
            if not onyx:
                raise ValueError("Onyx is needed to read it")
            return _ask_onyx(path, onyx)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    found = []
    for entry in (x for x in _parse_dta(text) if isinstance(x, list)):
        values = {x[0].lower(): x[1] for x in entry
                  if isinstance(x, list) and len(x) > 1
                  and isinstance(x[0], str) and isinstance(x[1], str)}
        audio = next((y[1] for x in entry if isinstance(x, list) and x and x[0] == "song"
                      for y in x if isinstance(y, list) and len(y) > 1
                      and y[0] == "name" and isinstance(y[1], str)), "")
        ranks = {x[0]: x[1] for group in entry if isinstance(group, list) and group
                 and group[0] == "rank" for x in group[1:]
                 if isinstance(x, list) and len(x) > 1 and isinstance(x[0], str)}
        pro = any(str(ranks.get(part, "0")) != "0" for part in ("real_guitar", "real_bass"))
        found.append((values.get("artist", "").replace("\\q", '"').strip(),
                      values.get("name", "").replace("\\q", '"').strip(),
                      audio.rsplit("/", 1)[-1], pro))
    if not any(title for _artist, title, _folder, _pro in found):
        raise ValueError("no song names inside")
    return [RockBandSong(path, index, artist, title, len(found), folder, pro)
            for index, (artist, title, folder, pro) in enumerate(found)]


def _read_rb4(path):
    """A Rock Band 4 song: fixed-length names, with its other files beside it."""
    with open(path, "rb") as fh:
        head = fh.read(548)
    if len(head) < 548:
        raise ValueError("the file is incomplete")
    title, artist = (head[at:at + 256].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
                     for at in (36, 292))
    if not title:
        raise ValueError("no song names inside")
    start = path[:-len(_RB4)]
    missing = [kind for kind in (".rbmid_ps4", ".mogg", ".mogg.dta")
               if not os.path.isfile(start + kind)]
    if missing:
        raise ValueError("the rest of the song is missing beside it: " + ", ".join(
            os.path.basename(start) + kind for kind in missing))
    return [RockBandSong(path, 0, artist, title)]


def _split_name(text):
    """("Title", "Artist") from Onyx's "Title (Artist)"; either may hold brackets."""
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += (text[at] == ")") - (text[at] == "(")
        if not depth:
            return text[:at].strip(), text[at + 1:-1].strip()
    return text.strip(), ""


def _ask_onyx(path, onyx):
    """Names from Onyx: it lists a pack, and simply opens a single song."""
    import yaml
    with tempfile.TemporaryDirectory(prefix="songmerge-names-",
                                     ignore_cleanup_errors=True) as room:
        project = Path(room) / "project"
        try:
            _run(onyx, ["import", path, "--to", str(project)])
        except OnyxError as exc:
            listed = [_split_name(line.split(": ", 1)[1]) for line in exc.lines
                      if re.match(r"\d+: .*\)$", line)]
            if "Found more than 1 song" not in "\n".join(exc.lines) or not listed:
                raise
            return [RockBandSong(path, index, artist, title, len(listed))
                    for index, (title, artist) in enumerate(listed)]
        about = (yaml.safe_load((project / "song.yml").read_text(encoding="utf-8"))
                 or {}).get("metadata") or {}
    title = str(about.get("title") or "").strip()
    if not title:
        raise ValueError("no song names inside")
    return [RockBandSong(path, 0, str(about.get("artist") or "").strip(), title)]


def fingerprint(song):
    digest = hashlib.sha256()
    size = os.path.getsize(song.path)
    with open(song.path, "rb") as fh:
        if size > _BIG:             # a whole disc: its start and size are enough
            digest.update(str(size).encode() + fh.read(1 << 24))
        else:
            for piece in iter(lambda: fh.read(1 << 20), b""):
                digest.update(piece)
    return ("rock band", digest.hexdigest(), song.index)


class OnyxError(RuntimeError):
    def __init__(self, lines):
        self.lines = lines
        # What went wrong comes before Onyx's list of what it was doing.
        told = lines[:next((n for n, x in enumerate(lines)
                            if x.startswith("Context (")), len(lines))]
        super().__init__("Onyx could not open it: " + " / ".join(told[-3:]))


def _run(onyx, args):
    done = subprocess.run([onyx, *args], cwd=os.path.dirname(onyx),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=900)
    if done.returncode:
        lines = [x.strip() for x in done.stdout.decode("utf-8", "replace").splitlines()
                 if x.strip()]
        raise OnyxError(lines)


def _song_folder(song, onyx, room, ffmpeg):
    """A copy of one unpacked song, laid out the way Onyx expects.

    Wii songs come as two folders ending _meta and _song, each with its own
    ``songs`` folder inside.
    """
    if not song.folder or song.folder in (".", ".."):
        raise RuntimeError("its song list does not name the song's folder.")
    here = Path(song.path).parent
    places = [here]
    for up in list(here.parents)[:3]:
        if up.name.lower().endswith("_meta"):
            places.append(up.with_name(up.name[:-5] + "_song") / here.relative_to(up))
    top = room / "unpacked"
    for place in places:
        if (place / song.folder).is_dir():
            shutil.copytree(place / song.folder, top / "songs" / song.folder,
                            dirs_exist_ok=True)
    copy = top / "songs" / song.folder
    if not copy.is_dir():
        raise RuntimeError(f"its folder \"{song.folder}\" is missing.")
    shutil.copyfile(song.path, top / "songs" / "songs.dta")
    sound = copy / (song.folder + ".bik")
    if sound.is_file() and not sound.with_suffix(".mogg").exists():
        with open(sound, "rb") as fh:
            plain = fh.read(3) in (b"BIK", b"KB2")
        if plain and ffmpeg:        # Onyx only takes the locked kind
            _unpack_wii_sound(sound, onyx, ffmpeg)
    return top


def _unpack_wii_sound(sound, onyx, ffmpeg):
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    about = subprocess.run([ffmpeg, "-hide_banner", "-i", str(sound)],
                           stdin=subprocess.DEVNULL, capture_output=True,
                           creationflags=hidden).stderr.decode("utf-8", "replace")
    tracks = len(re.findall(r"Stream #0:\d+.*: Audio:", about))
    if not tracks:
        raise RuntimeError("its sound could not be read.")
    ogg = sound.with_suffix(".ogg")
    joined = "".join(f"[0:a:{n}]" for n in range(tracks)) + (
        f"amerge=inputs={tracks}[a]" if tracks > 1 else "anull[a]")
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(sound), "-filter_complex",
                    joined, "-map", "[a]", "-c:a", "libvorbis", "-q:a", "6", str(ogg)],
                   stdin=subprocess.DEVNULL, check=True, timeout=900,
                   creationflags=hidden)
    _run(onyx, ["mogg", str(ogg), "--to", str(sound.with_suffix(".mogg"))])
    ogg.unlink()
    sound.unlink()


def to_clone_hero(song, onyx, work_dir, ffmpeg=None):
    """Turn one song into a Clone Hero folder below ``work_dir``."""
    import yaml
    import zipfile

    room = Path(tempfile.mkdtemp(prefix="rb-", dir=work_dir))
    project = room / "project"
    # A single-song file takes no index.
    pick = ["--index", str(song.index)] if song.count > 1 else []
    source = song.path
    if os.path.basename(source).lower() == "songs.dta":
        source = str(_song_folder(song, onyx, room, ffmpeg))
    _run(onyx, ["import", source, *pick, "--to", str(project)])
    recipe = project / "song.yml"
    data = yaml.safe_load(recipe.read_text(encoding="utf-8"))
    made = str((data.get("metadata") or {}).get("title") or "").strip()
    if made.casefold() != song.title.casefold():    # a pack read in another order
        raise RuntimeError(f"Onyx opened \"{made}\" instead of \"{song.title}\".")
    data["targets"] = {"ps": {"game": "ps"}}
    recipe.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    packed = room / "song.zip"
    _run(onyx, ["build", str(recipe), "--target", "ps", "--to", str(packed)])
    folder = room / "song"
    folder.mkdir()
    with zipfile.ZipFile(packed) as source:
        for item in source.infolist():
            if not item.is_dir():       # flat: one song, short paths
                (folder / os.path.basename(item.filename)).write_bytes(source.read(item))
    if not (folder / "notes.mid").is_file():
        raise RuntimeError("Onyx made no chart from it.")
    shutil.rmtree(project, ignore_errors=True)
    shutil.rmtree(room / "unpacked", ignore_errors=True)
    packed.unlink()
    return str(folder)
