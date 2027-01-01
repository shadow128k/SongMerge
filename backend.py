
"""SongMerge backend: convert Rocksmith and merge Clone Hero Expert drums."""

import hashlib
import os
import re
import sys
import threading
import traceback
import tempfile
import time
import shutil
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
import subprocess

# Stop black console windows flashing up whenever FFmpeg or another helper
# program is started in the background (Windows only).
if sys.platform == "win32":
    _real_popen_init = subprocess.Popen.__init__

    def _quiet_popen_init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | 0x08000000
        _real_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _quiet_popen_init

try:
    import winsound
except ImportError:
    winsound = None


_conversion_lock = threading.Lock()


@lru_cache(65536)
def _match_normalize(value):
    # Drop Latin accents only; other scripts' combining marks change the letter.
    value = unicodedata.normalize("NFKD", value or "")
    value = re.sub(r"[\u0300-\u036f]", "", value)
    value = unicodedata.normalize("NFC", value).casefold().replace("&", "and")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", " ", value)).strip()


@lru_cache(65536)
def _letters(text):
    """One bit for every letter and every repeat of it, to compare at a glance."""
    bits, seen = 0, {}
    for letter in text:
        again = seen[letter] = seen.get(letter, -1) + 1
        bits |= 1 << (ord(letter) % 64 * 8 + min(again, 7))
    return bits


def _titles_differ(a, b):
    """True only when two titles share too few letters to ever match, which
    settles nearly every pair in a library at once."""
    # Never fewer than are really shared: letters past the eighth, or sharing a
    # bit, are missing from both sides, so they are counted as shared.
    x, y = _letters(a), _letters(b)
    hidden = min(len(a) - x.bit_count(), len(b) - y.bit_count())
    return 2.0 * ((x & y).bit_count() + hidden) / (len(a) + len(b)) < 0.72


@lru_cache(65536)
def _without_note(name):
    return _VERSION_NOTE.sub("", name or "")


_VERSION_NOTE = re.compile(
    r"\s*[(\[][^()\[\]]*\b(?:live|2x|1x|bass pedal|rock band|guitar hero|rb\d?|gh\w*|"
    r"remaster(?:ed)?|version|cover|wavegroup|expert\+?)(?![^\W_])[^()\[\]]*[)\]]", re.IGNORECASE)


def _metadata_score(artist_a, title_a, artist_b, title_b):
    """Name similarity; a bracketed note such as "(live)" or "(Rock Band 2)" on
    either side names a version, not another song."""
    names = (artist_a, title_a, artist_b, title_b)
    plain = tuple(map(_without_note, names))
    score = _name_score(*names)
    return max(score, _name_score(*plain)) if plain != names else score


def _name_score(artist_a, title_a, artist_b, title_b):
    """Conservative artist/title similarity for song-folder matching."""
    a_title, b_title = _match_normalize(title_a), _match_normalize(title_b)
    if not a_title or not b_title or _titles_differ(a_title, b_title):
        return 0.0
    a_artist, b_artist = _match_normalize(artist_a), _match_normalize(artist_b)
    title_score = SequenceMatcher(None, a_title, b_title).ratio()
    artist_score = SequenceMatcher(None, a_artist, b_artist).ratio()
    combined = SequenceMatcher(
        None, f"{a_artist} {a_title}".strip(),
        f"{b_artist} {b_title}".strip(),
    ).ratio()
    if title_score >= 0.92 and (artist_score >= 0.72 or not a_artist or not b_artist):
        return max(combined, 0.92)
    if title_score >= 0.72 and artist_score >= 0.72 and combined >= 0.82:
        return combined
    return 0.0


def _read_psarc_songs(psarc_path):
    """Artist/title of every song in a PSARC, without decoding audio."""
    _prepare_psarc2feedpak_import()
    from construct import BytesInteger, GreedyRange, Struct
    from psarc2feedpak import psarc as psarc_reader
    from psarc2feedpak.crypto import decrypt_toc

    with open(psarc_path, "rb") as source:
        header = psarc_reader._HEADER.parse_stream(source)
        toc = source.read(header.toc_size - 32)
        if header.flags & 4:
            toc = decrypt_toc(toc)
        parsed = Struct(
            "entries" / psarc_reader._ENTRY[header.n_entries],
            "zlengths" / GreedyRange(BytesInteger(2)),
        ).parse(toc)
        zlengths = list(parsed.zlengths)
        songs = []
        names = psarc_reader._read_entry(
            source, parsed.entries[0], zlengths
        ).decode(errors="replace").replace("\\", "/").splitlines()
        for index, name in enumerate(names):
            if "/manifests/" not in f"/{name}" or not name.lower().endswith(".json"):
                continue
            import json
            manifest = json.loads(psarc_reader._read_entry(
                source, parsed.entries[index + 1], zlengths
            ).decode("utf-8", errors="replace"))
            for entry in manifest.get("Entries", {}).values():
                attrs = entry.get("Attributes") or {}
                title = attrs.get("SongName")
                artist = attrs.get("ArtistName")
                if title:
                    song = {"artist": artist or "", "title": title}
                    if song not in songs:
                        songs.append(song)
    return songs


def _read_psarc_metadata(psarc_path):
    """The first song's artist/title, or None."""
    songs = _read_psarc_songs(psarc_path)
    return songs[0] if songs else None


def _find_ch_song_folders(root):
    """Yield Clone Hero song folders below a selected song or library root."""
    if not os.path.isdir(root):
        return
    for directory, subdirs, filenames in os.walk(root):
        names = {name.lower() for name in filenames}
        if "notes.mid" in names or "notes.chart" in names:
            yield directory
            subdirs[:] = []


def _find_rock_band_songs(root, log_callback, failures):
    """Rock Band and Guitar Hero songs below a folder; matched by name, converted
    only if used."""
    import rockband
    from concurrent.futures import ThreadPoolExecutor
    files = []
    for directory, subdirs, names in os.walk(root):
        if {name.lower() for name in names} & {"notes.mid", "notes.chart"}:
            subdirs[:] = []
            continue
        files += [path for path in (os.path.join(directory, name) for name in names)
                  if rockband.is_song_file(path)]
    if not files:
        return []
    onyx = rockband.find_onyx(_app_directory())
    if not onyx:
        reason = ("Left out because Onyx was not found. Put its folder, named onyx, in "
                  "Documents\\SongMerge.")
        failures.append({"label": f"{len(files)} Rock Band or Guitar Hero files", "reason": reason})
        log_callback(f"{len(files)} Rock Band or Guitar Hero files: {reason}")
        return []
    songs = []

    def read(path):
        try:
            return [song for song in rockband.read_songs(path, onyx) if song.title], None
        except Exception as exc:
            return [], exc

    with ThreadPoolExecutor(3) as pool:     # Onyx takes about a second for each
        for path, (found, problem) in zip(files, pool.map(read, files)):
            songs += found
            if problem:
                failures.append({"label": path, "reason": f"This song file could not be read: {problem}"})
                log_callback(f"Skipped unreadable song file {path}: {problem}")
    log_callback(f"Rock Band and Guitar Hero songs found: {len(songs)}.")
    return songs


def _ready_versions(job, work_dir, log_callback):
    """The job's versions as Clone Hero folders, Rock Band songs converted."""
    import rockband
    folders, origins, problem = [], {}, None
    for version in job.get("versions") or [job["ch_dir"]]:
        folder = version
        if isinstance(version, rockband.RockBandSong):
            log_callback(f"Converting game song with Onyx: {version}")
            try:
                folder = rockband.to_clone_hero(
                    version, rockband.find_onyx(_app_directory()), work_dir,
                    _prepare_ffmpeg())
            except Exception as exc:
                problem = exc
                log_callback(f"Skipped game song {version}: {exc}")
                continue
            log_callback(f"Converted to: {folder}")
        folders.append(folder)
        origins[folder] = str(version)
    if not folders:
        raise RuntimeError(f"The Rock Band or Guitar Hero song could not be used: {problem}")
    return folders, origins


def _prepare_clonepack_import():
    """Locate the bundled clonepack package."""
    import clonepack_stage
    clonepack_stage.prepare_clonepack(_resource_directories())


def _parse_ch_chart(song_dir):
    """Read a Clone Hero song's chart with clonepack (MIDI first, then .chart)."""
    _prepare_clonepack_import()
    from clonepack import chart as chart_reader
    from clonepack import ini as ini_reader
    from clonepack import mid as mid_reader

    def find(*names):
        for name in names:
            path = os.path.join(song_dir, name)
            if os.path.isfile(path):
                return path
        return None

    ini_path = find("song.ini", "Song.ini")
    ini = ini_reader.parse(ini_path) if ini_path else {}
    mid_path = find("notes.mid", "Notes.mid")
    chart_path = find("notes.chart", "Notes.chart")
    five_hint = str(ini.get("five_lane_drums", "")).lower() in ("true", "1", "yes", "on")
    pro_hint = str(ini.get("pro_drums", "")).lower() in ("true", "1", "yes", "on")
    parsed = None
    if mid_path:
        try:
            parsed = mid_reader.parse(mid_path, five_lane=five_hint and not pro_hint)
        except Exception:
            if not chart_path:
                raise
    if parsed is None and chart_path:
        parsed = chart_reader.parse(chart_path)
    return ini, parsed


def _read_ch_metadata(song_dir):
    # song.ini nearly always has both names; reading every chart of a big
    # library as well takes minutes.
    _prepare_clonepack_import()
    from clonepack import ini as ini_reader
    ini_path = os.path.join(song_dir, "song.ini")
    parsed, ini = None, ini_reader.parse(ini_path) if os.path.isfile(ini_path) else {}
    if not (ini.get("artist") and (ini.get("name") or ini.get("title"))):
        ini, parsed = _parse_ch_chart(song_dir)
    artist = ini.get("artist", "").strip().strip('"')
    title = (ini.get("name") or ini.get("title") or "").strip().strip('"')
    if artist and title:
        return {"artist": artist, "title": title}
    # .chart [Song] keys are capitalised ("Name", "Artist").
    meta = {str(key).lower(): value
            for key, value in (parsed or {}).get("song_meta", {}).items()}
    return {
        "artist": artist or str(meta.get("artist") or "").strip(),
        "title": title or str(meta.get("name") or meta.get("title") or "").strip(),
    }


def _read_ch_drum_format(song_dir):
    """Return the chart's drum layout (``five`` or ``pro``)."""
    _, parsed = _parse_ch_chart(song_dir)
    return (parsed or {}).get("drum_format")


def _song_selector(ch_dir):
    """Pick the Clone Hero chart's song out of a multi-song PSARC."""
    def select(songs):
        wanted = _read_ch_metadata(ch_dir)
        scored = [(_metadata_score(wanted["artist"], wanted["title"],
                                   attrs.get("ArtistName", ""),
                                   attrs.get("SongName", "")), key)
                  for key, attrs in songs]
        best = max(scored, default=(0.0, None))
        return [best[1]] if best[0] else []
    return select


def _list_psarc_files(path):
    if os.path.isfile(path):
        return [path] if path.lower().endswith(".psarc") else []
    if os.path.isdir(path):
        return sorted(
            os.path.join(directory, name)
            for directory, _subdirs, files in os.walk(path)
            for name in files if name.lower().endswith(".psarc")
        )
    return []


def _same_files(ch_dir):
    """Identifies copies of one Clone Hero version kept in several folders."""
    marks = []
    for name in sorted(os.listdir(ch_dir)):
        path = os.path.join(ch_dir, name)
        if name.lower() in ("notes.mid", "notes.chart"):
            with open(path, "rb") as fh:
                marks.append((name.lower(), hashlib.sha256(fh.read()).hexdigest()))
        elif name.lower().endswith((".ogg", ".opus", ".mp3", ".wav")):
            marks.append((name.lower(), os.path.getsize(path)))
    return tuple(marks)


def _versions(matches):
    """Every different Clone Hero version of the matched song, best name first.
    Which one is used is decided later, by the recordings (best_version)."""
    import rockband
    if matches and matches[0]["score"] >= 0.92:
        matches = [x for x in matches if x["score"] >= 0.92]
    seen, folders = set(), []
    for match in matches:
        path = match["path"]
        marks = _same_files(path) if isinstance(path, str) else rockband.fingerprint(path)
        if marks not in seen:
            seen.add(marks)
            folders.append(match["path"])
    return folders


def _choose_match(kind, metadata, matches, resolver):
    if len(matches) == 1:
        return matches[0]["path"]
    if len(matches) > 1 and resolver:
        return resolver(kind, metadata, matches)
    return None


def _song_name(meta):
    meta = meta or {}
    return ": ".join(x for x in (meta.get("artist"), meta.get("title")) if x)


def _pro_parts(ch_dir):
    """How many of Pro Guitar, Pro Bass and Pro Keys a Clone Hero song has;
    0 when it has neither Pro Guitar nor Pro Bass."""
    path = next((os.path.join(ch_dir, name) for name in os.listdir(ch_dir)
                 if name.lower() == "notes.mid"), None)
    if not path:
        return 0
    with open(path, "rb") as fh:
        data = fh.read()
    # Only the tracks' names and sizes are looked at: reading whole charts would
    # take minutes in a big library. An empty track is a few bytes long.
    found, at = set(), 14
    while data[at:at + 4] == b"MTrk":
        size = int.from_bytes(data[at + 4:at + 8], "big")
        name = re.search(rb"PART REAL_(GUITAR|BASS|KEYS)", data[at + 8:at + 72])
        if name and size > 200:
            found.add(name[1])
        at += 8 + size
    return len(found) if found & {b"GUITAR", b"BASS"} else 0


def _jobs_without_rocksmith(records, log_callback):
    """One job for every song with a Pro Guitar or Pro Bass part, from
    ``records`` [(Clone Hero folder or game song, artist/title)].

    Of several versions the one with most real parts, then most separate tracks,
    is used. A game song's parts are only known once it is opened, so a folder
    known to have them goes first."""
    found = []
    for source, meta in records:
        parts = tracks = 0
        if not isinstance(source, str) and source.pro is False:
            continue
        if isinstance(source, str):
            try:
                parts = _pro_parts(source)
            except Exception as exc:
                log_callback(f"Skipped unreadable chart {source}: {exc}")
            if not parts:
                continue
            tracks = sum(name.lower().endswith((".ogg", ".opus", ".mp3", ".wav"))
                         for name in os.listdir(source))
        found.append(((-parts, -tracks, str(source).lower()), source, meta))
    found.sort(key=lambda item: item[0])
    jobs = []
    for _key, source, meta in found:
        if any(_metadata_score(meta["artist"], meta["title"], job["meta"]["artist"],
                               job["meta"]["title"]) >= 0.92 for job in jobs):
            continue
        jobs.append({"rs_path": None, "ch_dir": source, "name": _song_name(meta), "meta": meta})
    jobs.sort(key=lambda job: job["name"].lower())
    log_callback(f"Songs to make without Rocksmith: {len(jobs)}.")
    return jobs


def _without_rocksmith_only(ch_root, log_callback):
    """Jobs when no Rocksmith songs were chosen at all."""
    failures, records = [], []
    for folder in _find_ch_song_folders(ch_root):
        try:
            if _pro_parts(folder):
                records.append((folder, _read_ch_metadata(folder)))
        except Exception as exc:
            failures.append({"label": folder, "reason": f"This chart could not be read: {exc}"})
    records += [(song, {"artist": song.artist, "title": song.title})
                for song in _find_rock_band_songs(ch_root, log_callback, failures)]
    jobs = _jobs_without_rocksmith(records, log_callback)
    if not jobs:
        failures.append({"label": ch_root, "reason":
                         "No songs with a Pro Guitar or Pro Bass part were found here."})
    return jobs, failures


def _song_file_name(meta):
    """The same naming as songs made from Rocksmith files."""
    raw = f"{meta['artist'] or 'Unknown'} - {meta['title'] or 'Unknown'}"
    return "".join(c if c.isalnum() or c in " -_'()." else "_" for c in raw).strip(" .")


def _build_conversion_jobs(rs_inputs, ch_root, batch_mode, resolver, log_callback,
                           without_rocksmith=False):
    """Resolve explicit pairs or metadata matches without converting archives."""
    jobs, failures = [], []
    ch_is_song = any(os.path.isfile(os.path.join(ch_root, name))
                     for name in ("notes.mid", "notes.chart", "Notes.mid", "Notes.chart"))
    rs_is_psarc = len(rs_inputs) == 1 and os.path.isfile(rs_inputs[0])

    # An explicitly chosen PSARC and song folder is already an unambiguous pair.
    if rs_is_psarc and ch_is_song and not batch_mode:
        return [{"rs_path": rs_inputs[0], "ch_dir": ch_root,
                 "name": _song_name(_read_psarc_metadata(rs_inputs[0]))}], failures

    # A single Clone Hero chart folder plus a Rocksmith library is still a
    # one-song job, even when sequential processing is enabled. Reverse-match
    # that song to its PSARC instead of treating every other library PSARC as
    # an unmatched batch failure.
    if not rs_is_psarc and ch_is_song:
        psarcs = [path for root in rs_inputs for path in _list_psarc_files(root)]
        if not psarcs:
            return [], [{"label": ch_root, "reason": "No Rocksmith songs were found in this folder."}]
        ch_meta = _read_ch_metadata(ch_root)
        candidates = []
        for psarc_path in psarcs:
            try:
                songs = _read_psarc_songs(psarc_path)
            except Exception as exc:
                log_callback(f"Skipped unreadable PSARC {psarc_path}: {exc}")
                continue
            scored = [(_metadata_score(ch_meta["artist"], ch_meta["title"],
                                       song["artist"], song["title"]), song)
                      for song in songs]
            score, rs_meta = max(scored, key=lambda item: item[0], default=(0.0, None))
            if score:
                candidates.append({"path": psarc_path, "artist": rs_meta["artist"],
                                   "title": rs_meta["title"], "score": score})
        candidates.sort(key=lambda item: (-item["score"], item["path"].lower()))
        selected = _choose_match("Rocksmith song", ch_meta, candidates, resolver)
        if selected:
            jobs.append({"rs_path": selected, "ch_dir": ch_root, "name": _song_name(ch_meta)})
        else:
            failures.append({"label": f"{ch_meta['artist']} — {ch_meta['title']}",
                             "reason": "No matching Rocksmith song was chosen.",
                             "candidates": candidates})
        return jobs, failures

    if not batch_mode and rs_is_psarc:
        rs_meta = _read_psarc_metadata(rs_inputs[0])
        if not rs_meta:
            return [], [{"label": os.path.basename(rs_inputs[0]),
                         "reason": "The file does not give the song's name."}]
        ch_dirs = list(_find_ch_song_folders(ch_root))
        if ch_is_song:
            ch_dirs = [ch_root]
        candidates = []
        for ch_dir in ch_dirs:
            try:
                ch_meta = _read_ch_metadata(ch_dir)
            except Exception as exc:
                log_callback(f"Skipped unreadable chart {ch_dir}: {exc}")
                continue
            score = _metadata_score(rs_meta.get("artist", ""), rs_meta.get("title", ""),
                                    ch_meta["artist"], ch_meta["title"])
            if score:
                candidates.append({"path": ch_dir, "artist": ch_meta["artist"],
                                   "title": ch_meta["title"], "score": score})
        for song in _find_rock_band_songs(ch_root, log_callback, failures):
            score = _metadata_score(rs_meta.get("artist", ""), rs_meta.get("title", ""),
                                    song.artist, song.title)
            if score:
                candidates.append({"path": song, "artist": song.artist,
                                   "title": song.title, "score": score})
        candidates.sort(key=lambda item: (-item["score"], str(item["path"]).lower()))
        versions = _versions(candidates)
        if versions:
            jobs.append({"rs_path": rs_inputs[0], "ch_dir": versions[0], "versions": versions,
                         "name": _song_name(rs_meta), "meta": rs_meta})
        else:
            label = f"{rs_meta.get('artist', '')} — {rs_meta.get('title', os.path.basename(rs_inputs[0]))}"
            failures.append({"label": label, "reason": "No matching Clone Hero, Rock Band or Guitar Hero song was found.",
                             "candidates": candidates})
        return jobs, failures

    if not batch_mode:
        return [], [{"label": "Nothing to merge", "reason":
                     "Choose one Rocksmith song and its matching song folder, or tick \"Merge all matching songs\"."}]

    ch_dirs = list(_find_ch_song_folders(ch_root))
    rock_band = _find_rock_band_songs(ch_root, log_callback, failures)
    if not ch_dirs and not rock_band:
        return [], failures + [{"label": ch_root, "reason":
                     "No Clone Hero, Rock Band or Guitar Hero songs were found in this folder."}]
    ch_records = [(song, {"artist": song.artist, "title": song.title}) for song in rock_band]
    for ch_dir in ch_dirs:
        try:
            meta = _read_ch_metadata(ch_dir)
        except Exception as exc:
            failures.append({"label": ch_dir, "reason": f"This chart could not be read: {exc}"})
            continue
        if meta.get("title"):
            ch_records.append((ch_dir, meta))

    skipped = 0
    taken = set()       # songs that do have a Rocksmith version
    for rs_input in rs_inputs:
        psarcs = _list_psarc_files(rs_input)
        if not psarcs:
            failures.append({"label": rs_input, "reason": "No Rocksmith songs were found here."})
            continue
        for psarc_path in psarcs:
            try:
                songs = _read_psarc_songs(psarc_path)
                if not songs:
                    failures.append({"label": os.path.basename(psarc_path),
                                     "reason": "The file does not give the song's name."})
                    continue
                for rs_meta in songs:
                    candidates = []
                    for ch_dir, ch_meta in ch_records:
                        score = _metadata_score(rs_meta["artist"], rs_meta["title"],
                                                ch_meta["artist"], ch_meta["title"])
                        if score:
                            candidates.append({"path": ch_dir, "artist": ch_meta["artist"],
                                               "title": ch_meta["title"], "score": score})
                    candidates.sort(key=lambda item: (-item["score"], str(item["path"]).lower()))
                    if not candidates and len(songs) > 1:
                        skipped += 1  # most of a bundle has no chart
                        continue
                    versions = _versions(candidates)
                    taken.update(str(x["path"]) for x in candidates if x["score"] >= 0.92)
                    taken.update(map(str, versions))
                    if versions:
                        jobs.append({"rs_path": psarc_path, "ch_dir": versions[0],
                                     "versions": versions, "name": _song_name(rs_meta), "meta": rs_meta})
                    else:
                        failures.append({"label": f"{rs_meta['artist']} — {rs_meta['title']}",
                                         "reason": "No matching Clone Hero, Rock Band or Guitar Hero song was found.",
                                         "candidates": candidates})
            except Exception as exc:
                failures.append({"label": os.path.basename(psarc_path), "reason": str(exc)})

    if skipped:
        log_callback(f"Songs in packs with no match, left out: {skipped}.")
    log_callback(f"Songs matched: {len(jobs)}. Not matched: {len(failures)}.")
    if without_rocksmith:
        jobs += _jobs_without_rocksmith(
            [x for x in ch_records if str(x[0]) not in taken], log_callback)
    return jobs, failures


def _beep(success):
    if winsound is None:
        return

    try:
        winsound.MessageBeep(
            winsound.MB_ICONINFORMATION if success
            else winsound.MB_ICONEXCLAMATION
        )
    except Exception:
        pass


def _app_directory():
    return os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, "frozen", False) else __file__
    ))


def _resource_directories():
    directories = []

    if getattr(sys, "_MEIPASS", None):
        directories.append(sys._MEIPASS)

    directories.append(_app_directory())

    return directories


def _prepare_psarc2feedpak_import():
    """Locate PSARC2FeedPak and register the external audio tools."""

    checked = []

    for base in _resource_directories():
        candidates = [
            base,
            os.path.join(base, "psarc2feedpak-main"),
        ]

        for path in candidates:
            package_root = os.path.abspath(path)

            if package_root not in checked:
                checked.append(package_root)

            package_dir = os.path.join(package_root, "psarc2feedpak")

            if os.path.isdir(package_dir):
                if package_root not in sys.path:
                    sys.path.insert(0, package_root)

                tools_dir = os.path.join(base, "tools")
                vgmstream_dir = os.path.join(tools_dir, "vgmstream")

                from psarc2feedpak import audio

                original_find = getattr(audio.find, "_songmerge_original_find", audio.find)

                def find_bundled_tool(name, extra_dirs=()):
                    candidates = [
                        os.path.join(vgmstream_dir, name + ".exe"),
                        os.path.join(tools_dir, name + ".exe"),
                    ]

                    for candidate in candidates:
                        if os.path.isfile(candidate):
                            return candidate

                    return original_find(name, extra_dirs)

                find_bundled_tool._songmerge_original_find = original_find
                audio.find = find_bundled_tool
                return

    raise ModuleNotFoundError(
        "Could not locate the bundled psarc2feedpak package.\n"
        "Locations checked:\n" + "\n".join(checked)
    )

def _prepare_ffmpeg():
    """Make the bundled FFmpeg executable available to the merge."""

    for base in _resource_directories():
        tools_dir = os.path.join(base, "tools")
        ffmpeg_path = os.path.join(tools_dir, "ffmpeg.exe")

        if os.path.isfile(ffmpeg_path):
            os.environ["PATH"] = (
                tools_dir + os.pathsep + os.environ.get("PATH", "")
            )
            return ffmpeg_path

    raise FileNotFoundError(
        "Could not locate tools\\ffmpeg.exe."
    )


class AlreadyMade(Exception):
    """The song is in the output folder already and is to be left alone."""


def _both_names(base):
    return [base + ".feedpak", base + " - Check timing.feedpak"]


class _Place:
    """Where a finished song goes, and what becomes of one already there.

    ``choice`` is "skip", "replace", "keep" (both) or "archive". Used as a
    context: an archived song is put back if making the new one fails."""

    def __init__(self, base, choice, archive_dir, log, without_rocksmith=False):
        self.base, self.note, self.log = base, "", log
        self.old = [path for path in _both_names(base) if os.path.exists(path)]
        self.archive_dir = archive_dir if choice == "archive" else None
        self.moved = []
        if not self.old:
            return
        if choice == "keep":
            number = 2
            while any(map(os.path.exists, _both_names(f"{base} ({number})"))):
                number += 1
            self.note = f" ({number})"
            self.base, self.old = base + self.note, []
        elif choice not in ("replace", "archive"):
            raise AlreadyMade("Already made.")
        elif without_rocksmith:         # never lose the fuller one
            import songmerge_core
            if not all(map(songmerge_core.made_without_rocksmith, self.old)):
                raise AlreadyMade("Already made with its Rocksmith parts.")

    def __enter__(self):
        if self.archive_dir:
            for path in self.old:
                os.makedirs(self.archive_dir, exist_ok=True)
                kept = os.path.join(self.archive_dir, os.path.basename(path))
                shutil.move(path, kept)
                self.moved.append((kept, path))
                self.log(f"Moved the old one to: {kept}")
        return self

    def __exit__(self, problem, *_rest):
        if problem:
            for kept, path in self.moved:
                shutil.move(kept, path)
                self.log(f"Put the old one back: {path}")
        return False

    def tidy(self, made):
        """Remove the replaced song if it was saved under the other name."""
        if not self.archive_dir:
            for path in self.old:
                if path != made and os.path.exists(path):
                    os.remove(path)


def _merge_with_clonepack(ch_dir, feedpak_path, output_path, config, log_callback,
                          versions=(), progress=None, title_note=""):
    """SongMerge's own merge, built on clonepack."""

    if not os.path.isdir(ch_dir):
        raise FileNotFoundError(f"Clone Hero folder not found:\n{ch_dir}")
    import clonepack_stage
    import songmerge_core
    clonepack_stage.prepare_clonepack(_resource_directories())
    ffmpeg_path = _prepare_ffmpeg()

    log_callback("Starting Clone Hero merge (clonepack)...")
    converted = None
    drums = {"open_hats": bool(config.get("advanced_hihats", True)),
             "fix_crashes": bool(config.get("crash_correction", False)),
             "flams": bool(config.get("flams", False))}
    if len(versions) > 1:
        ch_dir, converted = songmerge_core.best_version(
            versions, feedpak_path, ffmpeg_path, log_callback, progress, drums)
    log_callback(f"Clone Hero folder: {ch_dir}")
    log_callback(f"Rocksmith package: {feedpak_path}")
    result = songmerge_core.merge(
        ch_dir, feedpak_path, output_path, ffmpeg_path, log_callback,
        manual_offset_ms=config.get("manual_offset_ms"),
        nudge_ms=config.get("nudge_ms", 0.0),
        include_vocals=bool(config.get("include_vocals", True)),
        converted=converted,
        drums=drums,
        even=bool(config.get("normalize_audio", True)),
        title_note=title_note,
    )
    log_callback(f"Created merged package: {result}")
    return result


def _make_without_rocksmith(ch_dir, meta, out_path, config, log_callback, made_already,
                            choice, archive_dir):
    """(the FeedPak written, a remark for the user or "")"""
    import clonepack_stage
    import songmerge_core
    clonepack_stage.prepare_clonepack(_resource_directories())
    base = os.path.join(out_path, _song_file_name(meta))
    if set(_both_names(base)) & set(made_already):
        raise FileExistsError("Another song with the same name was made in this run.")
    with _Place(base, choice, archive_dir, log_callback, without_rocksmith=True) as place:
        path = place.base + ".feedpak"
        remark = songmerge_core.standalone(
            ch_dir, path, _prepare_ffmpeg(), log_callback,
            {"open_hats": bool(config.get("advanced_hihats", True)),
             "fix_crashes": bool(config.get("crash_correction", False)),
             "flams": bool(config.get("flams", False))},
            bool(config.get("normalize_audio", True)), bool(config.get("include_vocals", True)),
            title_note=place.note)
    place.tidy(path)
    log_callback(f"Created: {path}")
    return path, remark


def run_conversion(config, progress_callback, log_callback, on_complete):
    if not _conversion_lock.acquire(blocking=False):
        on_complete(False, "Songs are already being merged.")
        return

    try:
        raw_rs_inputs = config.get("rs_paths") or config.get("rs_path", "")
        if isinstance(raw_rs_inputs, (list, tuple)):
            rs_inputs = [str(path).strip().strip('"').strip("'")
                         for path in raw_rs_inputs if str(path).strip()]
        else:
            rs_inputs = [line.strip().strip('"').strip("'")
                         for line in str(raw_rs_inputs).splitlines() if line.strip()]
        rs_inputs = [os.path.abspath(os.path.expanduser(path)) for path in rs_inputs]
        ch_path = os.path.abspath(os.path.expanduser(config.get("ch_path", "")))
        out_path = os.path.abspath(os.path.expanduser(config["out_path"]))
        batch_mode = bool(config.get("batch_mode", False))

        without_rocksmith = bool(config.get("without_rocksmith", False))
        if not (rs_inputs or without_rocksmith) or any(not os.path.exists(path) for path in rs_inputs):
            raise FileNotFoundError("The Rocksmith song or folder was not found.")
        if not ch_path or not os.path.isdir(ch_path):
            raise FileNotFoundError("The Clone Hero, Rock Band or Guitar Hero folder was not found.")

        os.makedirs(out_path, exist_ok=True)
        choice = config.get("already_made", "skip")
        archive_dir = os.path.join(os.path.dirname(out_path), "Archive",
                                   time.strftime("%Y-%m-%d %H-%M-%S"))
        log_callback("Finding matching songs...")
        log_callback(f"Rocksmith input: {', '.join(rs_inputs)}")
        log_callback(f"Clone Hero input: {ch_path}")
        log_callback(f"Output folder: {out_path}")

        _prepare_psarc2feedpak_import()
        if rs_inputs:
            jobs, matching_failures = _build_conversion_jobs(
                rs_inputs, ch_path, batch_mode,
                config.get("match_resolver"), log_callback, without_rocksmith,
            )
        else:
            jobs, matching_failures = _without_rocksmith_only(ch_path, log_callback)
        if not jobs:
            reasons = "\n".join(
                f"{item['label']}: {item['reason']}" for item in matching_failures
            ) or "No matching song pair was found."
            raise ValueError(reasons)

        from psarc2feedpak.convert import convert, ConversionError
        from psarc2feedpak.settings import Options

        conversion_options = Options(
            normalize_audio=bool(config.get("normalize_audio", True)),
        )
        successes = []
        failures = list(matching_failures)
        skipped_songs = []
        song_done = config.get("song_done") or (lambda *_about: None)
        stop = config.get("stop")

        # Each source package is temporary; only final merged FeedPaks remain.
        with tempfile.TemporaryDirectory(prefix="songmerge-") as work_dir:
            for index, job in enumerate(jobs, 1):
                if stop is not None and stop.is_set():
                    log_callback(f"Stopped before song {index} of {len(jobs)}.")
                    break
                rs_path = job["rs_path"]
                label = os.path.basename(rs_path or str(job["ch_dir"]))
                name = job.get("name") or os.path.splitext(label)[0]
                log_callback(f"\nSong {index}/{len(jobs)}: {label}")
                total = len(jobs)

                def step(part, text, _i=index, _n=total, _name=name):
                    progress_callback(
                        ((_i - 1) + part) / _n, f"Song {_i}/{_n}: {_name}\n{text}"
                    )

                step(0.0, "reading Rocksmith file" if rs_path else "reading the song")
                try:
                    if choice == "skip" and job.get("meta"):    # before any slow work
                        there = _both_names(os.path.join(out_path, _song_file_name(job["meta"])))
                        if any(os.path.exists(x) for x in there) and not set(there) & set(successes):
                            raise AlreadyMade("Already made.")
                    job_dir = os.path.join(work_dir, str(index))
                    os.makedirs(job_dir, exist_ok=True)
                    if not all(isinstance(v, str) for v in job.get("versions") or [job["ch_dir"]]):
                        step(0.02, "converting game song")
                    versions, origins = _ready_versions(job, job_dir, log_callback)
                    ch_dir = versions[0]
                    if not rs_path:
                        step(0.4, "making the song without Rocksmith")
                        made, remark = _make_without_rocksmith(
                            ch_dir, job["meta"], out_path, config, log_callback, successes,
                            choice, archive_dir)
                        step(1.0, "finished")
                        successes.append(made)
                        song_done(name, "Done", remark)
                        continue
                    written = convert(
                        rs_path, out_dir=job_dir, options=conversion_options,
                        select=_song_selector(ch_dir),
                        log=log_callback,
                    )
                    if not written:
                        raise ConversionError("The Rocksmith file could not be converted.")
                    if len(written) != 1:
                        raise ConversionError(
                            f"{len(written)} songs in this Rocksmith file match. Choose one song's folder at a time."
                        )
                    feedpak_path = os.path.abspath(str(written[0]))
                    if not os.path.isfile(feedpak_path):
                        raise FileNotFoundError(f"Converted FeedPak not found: {feedpak_path}")
                    base = os.path.join(
                        out_path, os.path.splitext(os.path.basename(feedpak_path))[0])
                    # Two songs in one run can share a file name (for example the
                    # same song from two games). Tell them apart by the Clone Hero
                    # folder they came from rather than failing.
                    if set(_both_names(base)) & set(successes):
                        folder = re.sub(
                            r'[<>:"/\\|?*]', "",
                            os.path.basename(os.path.dirname(origins[ch_dir]))
                            or os.path.basename(origins[ch_dir]),
                        ).strip()
                        base = f"{base} ({folder})"
                        if set(_both_names(base)) & set(successes):
                            raise FileExistsError(
                                "Another song with the same name was made in this run.")
                    with _Place(base, choice, archive_dir, log_callback) as place:
                        step(0.4, "matching the drums")
                        merged_path = _merge_with_clonepack(
                            ch_dir, feedpak_path, place.base + ".feedpak", config, log_callback,
                            versions,
                            lambda n, of: step(0.4 + 0.4 * (n - 1) / of,
                                               f"comparing version {n} of {of}"),
                            place.note,
                        )
                    place.tidy(merged_path)
                    step(1.0, "finished")
                    successes.append(merged_path)
                    song_done(name, "Done, check timing" if merged_path.endswith(" - Check timing.feedpak") else "Done", "")
                except AlreadyMade as exc:
                    skipped_songs.append(name)
                    song_done(name, "Skipped", str(exc))
                    log_callback(f"Skipped: {name}: {exc}")
                except Exception as exc:
                    failures.append({"label": label, "reason": str(exc)})
                    song_done(name, "Not made", str(exc))
                    log_callback(f"FAILED: {label}: {exc}")
                    log_callback(traceback.format_exc())
                    if not batch_mode:
                        break
                finally:        # a long batch must not pile up unpacked songs
                    shutil.rmtree(os.path.join(work_dir, str(index)), ignore_errors=True)

        summary_lines = [f"Finished: {len(successes)} made, {len(skipped_songs)} skipped, {len(failures)} not made."]
        if successes:
            summary_lines += ["", "Created:"] + successes
        if failures:
            summary_lines += ["", "Needs attention:"] + [
                f"{item['label']}: {item['reason']}" for item in failures
            ]
        log_callback(summary_lines[0])
        ok = bool(successes)
        _beep(ok)
        on_complete(ok, "\n".join(summary_lines))

    except Exception as exc:
        details = traceback.format_exc()
        log_callback(f"Conversion failed: {exc}\n{details}")
        _beep(False)
        on_complete(False, f"Nothing was made:\n{exc}")

    finally:
        _conversion_lock.release()
