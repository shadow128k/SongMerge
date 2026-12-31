"""Read Rock Band 3 song files (Xbox 360 "CON"/"LIVE") through Onyx.

Onyx (https://github.com/mtolly/onyx) is a separate GPL program that is run, not
bundled. Names are read straight from the file so a library can be matched
without converting it; only a matched song is turned into a Clone Hero folder.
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
    ".exe", ".dll", ".psarc", ".feedpak", ".sng", ".pdf", ".json", ".iso",
}


class RockBandSong:
    """One song inside a Rock Band file; ``index`` is its place in a pack."""

    def __init__(self, path, index, artist, title):
        self.path, self.index = path, index
        self.artist, self.title = artist, title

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


def is_song_file(path):
    if os.path.splitext(path)[1].lower() in _OTHER_FILES:
        return False
    try:
        with open(path, "rb") as fh:
            return fh.read(4) in (b"CON ", b"LIVE")
    except OSError:
        return False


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
    raise ValueError("no Rock Band song list inside")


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


def read_songs(path):
    """Every song in the file, without unpacking its audio."""
    raw = _dta_bytes(path)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    songs = []
    for index, entry in enumerate(x for x in _parse_dta(text) if isinstance(x, list)):
        values = {x[0].lower(): x[1] for x in entry
                  if isinstance(x, list) and len(x) > 1
                  and isinstance(x[0], str) and isinstance(x[1], str)}
        songs.append(RockBandSong(path, index,
                                  values.get("artist", "").replace("\\q", '"').strip(),
                                  values.get("name", "").replace("\\q", '"').strip()))
    if not any(song.title for song in songs):
        raise ValueError("no song names inside")
    return songs


def fingerprint(song):
    digest = hashlib.sha256()
    with open(song.path, "rb") as fh:
        for piece in iter(lambda: fh.read(1 << 20), b""):
            digest.update(piece)
    return ("rock band", digest.hexdigest(), song.index)


def _run(onyx, args):
    done = subprocess.run([onyx, *args], cwd=os.path.dirname(onyx),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=900)
    if done.returncode:
        lines = [x.strip() for x in done.stdout.decode("utf-8", "replace").splitlines()
                 if x.strip()]
        raise RuntimeError("Onyx could not open it: " + " / ".join(lines[-3:]))


def to_clone_hero(song, onyx, work_dir):
    """Turn one song into a Clone Hero folder below ``work_dir``."""
    import yaml
    import zipfile

    room = Path(tempfile.mkdtemp(prefix="rb-", dir=work_dir))
    project = room / "project"
    # A single-song file takes no index.
    pick = ["--index", str(song.index)] if len(read_songs(song.path)) > 1 else []
    _run(onyx, ["import", song.path, *pick, "--to", str(project)])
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
    packed.unlink()
    return str(folder)
