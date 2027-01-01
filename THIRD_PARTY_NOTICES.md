# Third-party notices

## PSARC2FeedPak

`psarc2feedpak-main/` is a modified copy of
[carelesshangman/psarc2feedpak](https://github.com/carelesshangman/psarc2feedpak),
used under the MIT License; see `psarc2feedpak-main/LICENSE`. It credits research by
[0x0L/rocksmith](https://github.com/0x0L/rocksmith) and the
[Rocksmith Custom Song Toolkit](https://github.com/rscustom/rocksmith-custom-song-toolkit).

## PyGuitarPro

[PyGuitarPro](https://github.com/Perlence/PyGuitarPro) reads Guitar Pro 3, 4 and 5
files. It is used unmodified under the GNU Lesser General Public License, version 3.
The license is in `licenses/PyGuitarPro-LICENSE.txt` and in the packaged app.
SongMerge can be built with another version of it; see [BUILDING.md](BUILDING.md).

## FFmpeg

The packaged app includes an unmodified shared LGPL build of
[FFmpeg](https://www.ffmpeg.org/) from
[FFmpeg-Builds](https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/tag/autobuild-2026-11-30-12-45).
Its source is
[FFmpeg commit 7deb6639f9](https://github.com/FFmpeg/FFmpeg/commit/7deb6639f9).
The licenses are in `_internal/licenses/ffmpeg/`.

## vgmstream

The packaged app includes [vgmstream](https://github.com/vgmstream/vgmstream) r2168.
Its license is in `_internal/tools/vgmstream/`.

## Onyx (not included)

SongMerge can run a separately installed copy of
[Onyx](https://github.com/mtolly/onyx) (GNU GPL v3) to open Rock Band and Guitar Hero
songs.

## FeedPak

SongMerge writes the FeedPak format, described at
[got-feedback/feedpak-spec](https://github.com/got-feedback/feedpak-spec).

## Python packages

The packaged app also includes Python and the packages listed in
`requirements-build.txt`, each under its own license.
