# -*- mode: python ; coding: utf-8 -*-

import glob

from PyInstaller.utils.hooks import collect_all


datas = [
    ('psarc2feedpak-main', 'psarc2feedpak-main'),
    ('clonepack-main', 'clonepack-main'),
    ('assets', 'assets'),
    ('USER_GUIDE.md', '.'),
    ('tools/ffmpeg-LICENSE.txt', 'licenses/ffmpeg'),
    ('licenses/PyGuitarPro-LICENSE.txt', 'licenses/PyGuitarPro'),
    ('licenses/GPL-3.0.txt', 'licenses/PyGuitarPro'),
    ('tools/vgmstream/COPYING', 'tools/vgmstream'),
    ('tools/vgmstream/README.md', 'tools/vgmstream'),
    ('tools/vgmstream/USAGE.md', 'tools/vgmstream'),
]

binaries = [
    ('tools/ffmpeg.exe', 'tools'),
    ('tools/vgmstream/vgmstream-cli.exe', 'tools/vgmstream'),
]
binaries += [(path, 'tools') for path in glob.glob('tools/*.dll')]
binaries += [
    (path, 'tools/vgmstream')
    for path in glob.glob('tools/vgmstream/*.dll')
]

hiddenimports = []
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

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SongMerge-Portable',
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
