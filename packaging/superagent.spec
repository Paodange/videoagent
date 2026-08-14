from pathlib import Path
import os

from PyInstaller.utils.hooks import collect_submodules


project = Path(SPEC).resolve().parent.parent
ffmpeg = os.environ["SUPERAGENT_FFMPEG"]
ffprobe = os.environ["SUPERAGENT_FFPROBE"]
hidden = (
    collect_submodules("mcp")
    + collect_submodules("pywinauto")
    + collect_submodules("faster_whisper")
    + collect_submodules("scenedetect")
)

a = Analysis(
    [str(project / "src" / "video_agent" / "desktop_main.py")],
    pathex=[str(project / "src")],
    binaries=[(ffmpeg, "tools"), (ffprobe, "tools")],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pyJianYingDraft"],
    noarchive=False,
)
pyz = PYZ(a.pure)

setup = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SuperAgent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)
mcp = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SuperAgent-MCP",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)
cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SuperAgent-CLI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)
bridge = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SuperAgent-Bridge",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)

COLLECT(
    setup,
    mcp,
    cli,
    bridge,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="SuperAgent",
)
