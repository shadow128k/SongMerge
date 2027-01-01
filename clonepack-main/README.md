# clonepack

Turns Clone Hero songs into FeedPak files for feedBack. SongMerge uses it to read the
Clone Hero side, and it also works by itself.

You need Python 3.9 or later and, for most songs, [FFmpeg](https://ffmpeg.org/).

    # one song
    python -m clonepack "C:\Songs\Artist - Title" "Artist - Title.feedpak" --ffmpeg C:\tools\ffmpeg.exe

    # a whole folder (skips songs already converted)
    python -m clonepack "C:\Songs" "C:\Output" --ffmpeg C:\tools\ffmpeg.exe

It writes drums, pro guitar, pro bass, pro keys, lyrics and vocals, the audio and its
separate tracks, sections and cover art.

| Option | What it does |
| --- | --- |
| `--ffmpeg PATH` | where FFmpeg is, if it is not on your PATH |
| `--five-fret` | also copy the five-fret guitar, bass and rhythm notes |
| `--five-lane-keys` | also copy the five-lane keys part |
| `--overwrite` | redo songs that were already converted |
| `--limit N` | stop after N songs |

MIT licensed; see `LICENSE`.
