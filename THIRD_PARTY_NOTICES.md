# Third-party notices

## PSARC2FeedPak

The source in `psarc2feedpak-main/` is distributed under the MIT License. Its
license text is included at `psarc2feedpak-main/LICENSE`. Its upstream project
is [carelesshangman/psarc2feedpak](https://github.com/carelesshangman/psarc2feedpak);
the attributed SongMerge fork is
[shadow128k/psarc2feedpak](https://github.com/shadow128k/psarc2feedpak).
The converter documentation credits reverse-engineering research by
[0x0L/rocksmith](https://github.com/0x0L/rocksmith) and the
[Rocksmith Custom Song Toolkit](https://github.com/rscustom/rocksmith-custom-song-toolkit).

## CH2FeedPak

SongMerge no longer uses or contains CH2FeedPak. Its Clone Hero reading and
writing is done by `clonepack-main/` (written from scratch for this project from
the public Clone Hero formats) and `songmerge_core.py`.

## PyGuitarPro

[PyGuitarPro](https://github.com/Perlence/PyGuitarPro) reads Guitar Pro 3, 4 and
5 files. It is used unmodified under the GNU Lesser General Public License,
version 3; the licence is in `licenses/PyGuitarPro-LICENSE.txt` and in the
packaged app. SongMerge's own source is public, so a build can be made with
another version of it. Guitar Pro 6 to 8, MIDI and MusicXML files are read by
SongMerge's own `scores.py`.

## FFmpeg

The application invokes FFmpeg for audio conversion and loudness
normalization. `build-tools.lock.json` pins an FFmpeg shared Windows build
whose reported configuration omits `--enable-gpl` and `--enable-nonfree`; its
archive license bundle is included in the packaged app under
`_internal/licenses/ffmpeg/`. FFmpeg and the libraries in that package remain
under their own licenses. Before public binary redistribution, provide the
corresponding source and other materials required for the exact build. See
the [official FFmpeg licensing guidance](https://www.ffmpeg.org/legal.html)
and [BUILDING.md](BUILDING.md).

## vgmstream

The application invokes vgmstream to extract supported Rocksmith audio. The
locked r2168 release and its license are included in the packaged app under
`_internal/tools/vgmstream/`. The tool binaries are fetched during a build and
are not stored in this source repository. See the
[vgmstream repository](https://github.com/vgmstream/vgmstream) for upstream
source and release details.

## Onyx (optional, not included)

SongMerge can run a separately installed copy of
[Onyx](https://github.com/mtolly/onyx) (GNU GPL v3) to read Rock Band songs. It
is not part of SongMerge and is not distributed with it.

## FeedPak specification and FeedBack

SongMerge writes packages for the FeedPak format; it does not include FeedBack.
The format specification is maintained at
[got-feedback/feedpak-spec](https://github.com/got-feedback/feedpak-spec).

## Dependencies

Python dependency licenses are distributed by their respective upstream
projects and package metadata. Review the installed dependency versions when
redistributing a bundled application.
