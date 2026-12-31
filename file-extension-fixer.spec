# -*- mode: python ; coding: utf-8 -*-
import ctypes.util
from pathlib import Path

extra_binaries = []
extra_datas = [('src/assets', 'assets')]

# Bundle host libmagic shared library and magic.mgc database for cross-distro AppImage portability.
magic_lib = ctypes.util.find_library('magic')
if magic_lib:
    for lib_dir in ('/usr/lib64', '/usr/lib', '/usr/lib/x86_64-linux-gnu', '/lib64', '/lib'):
        candidate = Path(lib_dir) / magic_lib
        if candidate.exists():
            extra_binaries.append((str(candidate.resolve()), '.'))
            break

for mgc_candidate in (
    '/usr/share/misc/magic.mgc',
    '/usr/share/file/misc/magic.mgc',
    '/usr/lib/file/magic.mgc',
    '/usr/lib64/file/magic.mgc',
):
    if Path(mgc_candidate).is_file():
        extra_datas.append((mgc_candidate, 'magic'))
        break

a = Analysis(
    ['src/main.py'],
    pathex=['src'],
    binaries=extra_binaries,
    datas=extra_datas,
    hiddenimports=['magic'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='file-extension-fixer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='file-extension-fixer',
)
