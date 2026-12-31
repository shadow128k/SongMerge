# SongMerge

SongMerge combines a Rocksmith PSARC song and its matching Clone Hero song into
one FeedPak with every playable part from both: Rocksmith guitar and bass with
full tone settings, and Clone Hero drums, pro keys, vocal sheet music, pro
guitar and bass, separate instrument tracks, star power, solo and fill markers.
Five-button guitar, bass and keys are left out. When the Clone Hero song has pro
guitar or bass, its FeedPak becomes the base and the Rocksmith parts are added.

The Windows app supports single-song and batch processing, matching song
folders by metadata, automatic and manual alignment controls, output
overwrite control, archiving of earlier output, and optional loudness
normalization. See [USER_GUIDE.md](USER_GUIDE.md) for setup and use.

## Source layout

- `ui.py`, `backend.py` — SongMerge interface and conversion workflow.
- `songmerge_core.py`, `clonepack_stage.py` — alignment and merge.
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
with its accompanying `_internal` and `tools` folders. A single-file build has
not been qualified.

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
ends in `- Check timing`. Each output still needs listening and visual review.

## Credits and independence

SongMerge is an independent community tool and is not affiliated with or
endorsed by Ubisoft, Rocksmith, Clone Hero, got-feedBack, FFmpeg, or vgmstream.
Format parsing builds on public community research; see the component
documentation and `THIRD_PARTY_NOTICES.md` for credits and license information.
Use only song files you are entitled to use.

## License

SongMerge-specific code and documentation, including `clonepack-main/`, are
MIT licensed; see the root `LICENSE` file. PSARC2FeedPak has its own included
MIT license. See `THIRD_PARTY_NOTICES.md` before redistributing a build.
