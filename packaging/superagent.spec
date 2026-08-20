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
    bridge,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="SuperAgent",
)
