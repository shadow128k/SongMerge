# Building SongMerge for Windows

Use a 64-bit Windows machine with Python 3.13.5 and PowerShell. This project
keeps the large external tool binaries out of Git; `build-tools.lock.json`
pins their download URLs and SHA-256 checksums.

```powershell
python -m venv .songmerge-venv
.\.songmerge-venv\Scripts\python.exe -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\scripts\fetch_build_tools.ps1
.\.songmerge-venv\Scripts\pyinstaller.exe --clean --noconfirm SongMerge.spec
```

The onedir output is `dist\SongMerge`. Keep its entire folder together. The
tool-fetch script checks archive hashes and verifies the FFmpeg version,
license flags, loudness filter and Vorbis encoder before installing files.

For a single-file build, run:

```powershell
.\.songmerge-venv\Scripts\pyinstaller.exe --clean --noconfirm `
  --distpath dist\single-file --workpath build\single-file `
  SongMerge-Onefile.spec
```

This produces `dist\single-file\SongMerge-Portable.exe`. The executable
extracts its bundled Python modules and audio tools when it starts, so first
launch can take longer than the onedir build. The v0.1.22 portable app was
launched and completed an isolated normalized conversion smoke check on
3 Dec 2026 (before v0.2.0).

The pinned FFmpeg package is a shared LGPL build with its license bundle
included. Public redistribution still requires the exact corresponding source
and applicable third-party notices, as described by FFmpeg's licensing guide.
SongMerge no longer contains CH2FeedPak.

## Installer

`installer\SongMerge.iss` builds a per-user Windows installer from the onedir
build with Inno Setup 6 (`winget install JRSoftware.InnoSetup`). Build the
onedir app first, then:

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\SongMerge.iss
```

The result is `dist\installer\SongMerge-Setup-0.3.11.exe`.
