# SongMerge

SongMerge makes songs for feedBack. It combines a Rocksmith song, Guitar Pro tab or
MIDI file with the same song from Clone Hero, Rock Band or Guitar Hero, and writes
one FeedPak with the playable parts from both.

- **From Rocksmith:** every guitar and bass part, with full tone settings.
- **From Guitar Pro, MIDI and MusicXML files:** every guitar, bass and keys part.
- **From Clone Hero, Rock Band and Guitar Hero:** drums, Pro Keys, Pro Guitar, Pro
  Bass, vocal sheet music, separate instrument tracks, star power, solo and fill
  markers.

It does one song or a whole folder, matches songs by artist and title, lines the two
recordings up by itself, and lists any song it skipped with the reason. It can also
make a song from one side only. See [USER_GUIDE.md](USER_GUIDE.md) for how to use it.

Rock Band and Guitar Hero game files need [Onyx](https://github.com/mtolly/onyx), a
separate free program. Clone Hero songs do not.

## Download

Get the installer from the
[latest release](https://github.com/shadow128k/SongMerge/releases/latest).

## Source layout

- `ui.py`, `backend.py` — SongMerge interface and conversion workflow.
- `songmerge_core.py`, `clonepack_stage.py` — alignment and merge.
- `scores.py` — reads Guitar Pro, MIDI and MusicXML files, chooses strings and frets
  where a file does not give them, and places the bars on a chart.
- `rockband.py` — opens Rock Band and Guitar Hero files through Onyx.
- `clonepack-main/` — Clone Hero chart reader and FeedPak writer (MIT, written
  for this project).
- `psarc2feedpak-main/` — Rocksmith PSARC conversion library, with its own
  upstream MIT license and documentation.
- `SongMerge.spec` — PyInstaller onedir build configuration.

## Requirements

- Windows 10 or later for the desktop app.
- Python 3.9 or later to run or build from source.
- Python packages listed in `requirements.txt` and
  `psarc2feedpak-main/pyproject.toml`.
- FFmpeg and vgmstream command-line tools for audio conversion and PSARC audio
  extraction. These large binaries are fetched by the pinned script in
  `scripts/fetch_build_tools.ps1`, rather than stored in Git. See
  [BUILDING.md](BUILDING.md) for the reproducible onedir build and
  `THIRD_PARTY_NOTICES.md` before redistributing it.

The supported desktop distribution is an onedir folder: keep `SongMerge.exe`
with its accompanying `_internal` and `tools` folders. A single-file build is also
released; it is slower to start.

## Run from source

Install the Python dependencies and fetch the pinned audio tools, then run:

```powershell
.\scripts\fetch_build_tools.ps1
python ui.py
```

To create the onedir application, use the pinned build dependencies and build
steps in [BUILDING.md](BUILDING.md):

```powershell
.\.songmerge-venv\Scripts\pyinstaller.exe --clean --noconfirm SongMerge.spec
```

## Timing behavior

SongMerge moves Clone Hero timing onto the
Rocksmith recording with one straight-line shift (steady offset plus slow
drift), found by comparing the two recordings through the whole song. Lyrics and
Lead/Bass note patterns are used when the recordings cannot be matched. There is
no beat-grid warp and no snapping. If the speed difference itself changes slowly
(an old tape), one gentle whole-song curve is used. Where the Rocksmith
beat map itself wanders off the recording, its measure lines, guitar and bass
notes and tone changes are moved back together. Clone Hero notes are moved the
same way where theirs is the one that wanders. When no timing is supported the file name
ends in `- Check timing`. Two recordings that are not the same take are lined up
measure by measure. Guitar Pro, MIDI and MusicXML files have no recording, so their
bars are placed on the Clone Hero chart instead. Each output still needs listening and visual review.

## Credits and independence

SongMerge is an independent community tool and is not affiliated with or
endorsed by Ubisoft, Rocksmith, Clone Hero, Harmonix, Activision, Arobas Music,
got-feedBack, Onyx, FFmpeg, or vgmstream.
Format parsing builds on public community research; see the component
documentation and `THIRD_PARTY_NOTICES.md` for credits and license information.
Use only song files you are entitled to use.

## License

SongMerge-specific code and documentation, including `clonepack-main/`, are
MIT licensed; see the root `LICENSE` file. PSARC2FeedPak has its own included
MIT license. See `THIRD_PARTY_NOTICES.md` before redistributing a build.
