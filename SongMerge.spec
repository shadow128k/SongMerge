
# -*- mode: python ; coding: utf-8 -*-

import glob

from PyInstaller.utils.hooks import collect_all

# Include the two Python source packages as data.
# backend.py locates and imports these at runtime.
datas = [
    ('psarc2feedpak-main', 'psarc2feedpak-main'),
    ('clonepack-main', 'clonepack-main'),
    ('assets', 'assets'),
    ('USER_GUIDE.md', '.'),
]

# External tools, preserving the folder structure expected by backend.py.
binaries = [
    ('tools/ffmpeg.exe', 'tools'),
    ('tools/vgmstream/vgmstream-cli.exe', 'tools/vgmstream'),
]

# FFmpeg is packaged as an LGPL shared build, so keep its companion DLLs beside
# the executable instead of shipping a statically linked GPL build.
binaries += [
    (path, 'tools')
    for path in glob.glob('tools/*.dll')
]

# vgmstream's Windows build loads codec libraries from beside the CLI.
# Package the full DLL set with it so audio extraction also works on machines
# that do not have vgmstream installed globally.
binaries += [
    (path, 'tools/vgmstream')
    for path in glob.glob('tools/vgmstream/*.dll')
]

# Keep the decoder's upstream license and usage notes with the distributed app.
datas += [
    ('tools/ffmpeg-LICENSE.txt', 'licenses/ffmpeg'),
    ('licenses/PyGuitarPro-LICENSE.txt', 'licenses/PyGuitarPro'),
    ('licenses/GPL-3.0.txt', 'licenses/PyGuitarPro'),
    ('tools/vgmstream/COPYING', 'tools/vgmstream'),
    ('tools/vgmstream/README.md', 'tools/vgmstream'),
    ('tools/vgmstream/USAGE.md', 'tools/vgmstream'),
]

hiddenimports = []

# Collect runtime dependencies, including dynamically imported modules.
for package in [
    'psarc2feedpak',
    'numpy',
    'yaml',
    'construct',
    'cryptography',
    'guitarpro',
]:
    tmp_ret = collect_all(package)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

a = Analysis(
    ['ui.py'],
    pathex=['psarc2feedpak-main'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PyQt6'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# Build the executable separately from its supporting files.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SongMerge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    icon='assets/songmerge.ico',
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# Create a folder-based distribution for the first test.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='SongMerge',
)
