from __future__ import annotations

import subprocess
from pathlib import Path
from video_agent.runtime import resolve_executable


class KeyframeExtractionError(RuntimeError):
    """表示 FFmpeg 关键帧抽取失败。"""


def extract_keyframe(source: Path, at_ms: int, output: Path) -> Path:
    """使用 FFmpeg 在指定时间抽取单张关键帧。

    参数:
        source: 待抽帧的视频文件路径。
        at_ms: 抽帧时间点，单位为毫秒。
        output: 已由调用方授权的关键帧输出路径。

    返回:
        抽取完成后的绝对输出路径。

    异常:
        KeyframeExtractionError: 参数无效、FFmpeg 不可用或抽帧失败时抛出。
        OSError: 输出目录无法创建时抛出。
    """
    source, output = source.resolve(), output.resolve()
    ffmpeg = resolve_executable("ffmpeg")
    if not source.is_file():
        raise KeyframeExtractionError(f"视频文件不存在: {source}")
    if at_ms < 0:
        raise KeyframeExtractionError("关键帧时间点不能小于零")
    if not ffmpeg:
        raise KeyframeExtractionError("未找到 ffmpeg")
    output.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{at_ms / 1000:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-y",
            str(output),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    if result.returncode or not output.is_file():
        raise KeyframeExtractionError(result.stderr.strip() or "FFmpeg 关键帧抽取失败")
    return output
