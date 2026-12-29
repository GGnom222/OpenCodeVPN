# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

ROOT = Path(SPECPATH)
APP_EXE = Path(os.environ.get('OPENCODE_VPN_APP_EXE', str(ROOT / 'dist' / 'OpenCode VPN.exe')))
if not APP_EXE.exists():
    raise SystemExit(f'Сначала соберите приложение: не найден {APP_EXE}')
RUNTIME_ZIP = Path(os.environ.get('OPENCODE_VPN_RUNTIME_ZIP', str(ROOT / 'build' / 'OpenCodeVPN-runtime.zip')))
if not RUNTIME_ZIP.exists():
    raise SystemExit(f'Сначала соберите компоненты: не найден {RUNTIME_ZIP} (python build_runtime.py)')

a = Analysis(
    [str(ROOT / 'installer.py')],
    pathex=[str(ROOT)],
    binaries=[(str(APP_EXE), '.')],
    datas=[
        (str(ROOT / 'assets' / 'app.ico'), '.'),
        (str(ROOT / 'assets' / 'banner.png'), '.'),
        (str(RUNTIME_ZIP), '.'),
    ],
    hiddenimports=[],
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
    a.binaries,
    a.datas,
    [],
    name='OpenCodeVPN-Setup-2.2.4',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / 'assets' / 'app.ico'),
)
