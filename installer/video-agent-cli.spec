# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec -- video-agent CLI (onefile)."""

import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, "src", "video_agent", "__main_cli__.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=[],
    hiddenimports=[
        "video_agent.cli",
        "video_agent.setup_config",
        "video_agent.diagnostics",
        "video_agent.environment",
        "typer",
        "rich",
    ],
    excludes=[
        "faster_whisper",
        "pywinauto",
        "pyautogui",
        "torch",
        "torchaudio",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="video-agent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
