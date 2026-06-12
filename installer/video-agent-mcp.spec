# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec -- video-agent-mcp MCP server (onedir)."""

import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, "src", "video_agent", "__main_mcp__.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=[],
    datas=[],
    hiddenimports=[
        "video_agent.mcp.server",
        "video_agent.mcp.jianying_tools",
        "video_agent.projects",
        "video_agent.media",
        "video_agent.analysis",
        "video_agent.styles",
        "video_agent.editing",
        "video_agent.security",
        "video_agent.storage.sqlite",
        "video_agent.config",
        "mcp",
        "fastmcp",
        "pydantic",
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
    [],
    exclude_binaries=True,
    name="video-agent-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="video-agent-mcp",
)
