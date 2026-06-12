from __future__ import annotations

import subprocess
from pathlib import Path

from video_agent.adapters.ffmpeg import extract_keyframe


def test_extract_keyframe_at_segment_midpoint(tmp_path: Path) -> None:
    """验证 FFmpeg 能在片段中点抽取关键帧到指定目录。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video = tmp_path / "video.mp4"
    output = tmp_path / "output" / "analysis" / "middle.jpg"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x240:d=2",
            "-c:v",
            "libx264",
            "-y",
            str(video),
        ],
        check=True,
        timeout=30,
    )

    result = extract_keyframe(video, 1000, output)

    assert result == output.resolve()
    assert output.is_file()
