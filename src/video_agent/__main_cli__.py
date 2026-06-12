"""PyInstaller 便携包 CLI 入口点。

在冻结模式下将 exe 所在目录前置到 PATH，确保 shutil.which 能发现
同目录下的 ffmpeg.exe / ffprobe.exe，避免修改 inspect_environment() 逻辑。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    _exe_dir = str(Path(sys.executable).parent.resolve())
    os.environ["PATH"] = _exe_dir + os.pathsep + os.environ.get("PATH", "")

from video_agent.cli import app

if __name__ == "__main__":
    app()
