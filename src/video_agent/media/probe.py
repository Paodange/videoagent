from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from video_agent.runtime import resolve_executable


class MediaProbeError(RuntimeError):
    """表示媒体探测失败。"""


class MediaStream(BaseModel):
    """描述媒体文件中的单个音视频流。"""

    model_config = ConfigDict(extra="forbid")

    index: int
    type: str
    codec: str | None = None
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    frame_rate: float | None = None
    sample_rate: int | None = None
    channels: int | None = None


class MediaInfo(BaseModel):
    """描述媒体文件的基础技术信息。"""

    model_config = ConfigDict(extra="forbid")

    path: Path
    size_bytes: int
    mtime_ns: int = 0
    duration_ms: int | None = None
    format_name: str | None = None
    streams: list[MediaStream]


def _milliseconds(value: str | None) -> int | None:
    """将秒数字符串转换为毫秒。

    参数:
        value: FFprobe 返回的秒数字符串。

    返回:
        四舍五入后的毫秒数；输入为空时返回 None。
    """
    return round(float(value) * 1000) if value else None


def _frame_rate(value: str | None) -> float | None:
    """将 FFprobe 帧率分数字符串转换为浮点数。

    参数:
        value: 例如 `30000/1001` 的帧率字符串。

    返回:
        浮点帧率；输入为空或分母为零时返回 None。
    """
    return float(Fraction(value)) if value and value != "0/0" else None


def probe_media(path: Path) -> MediaInfo:
    """使用 FFprobe 读取媒体文件基础信息。

    参数:
        path: 需要探测的本地媒体文件路径。

    返回:
        归一化后的媒体信息。

    异常:
        MediaProbeError: 文件不存在、FFprobe 不可用或探测失败时抛出。
    """
    path = path.resolve()
    ffprobe = resolve_executable("ffprobe")
    if not path.is_file():
        raise MediaProbeError(f"媒体文件不存在: {path}")
    if not ffprobe:
        raise MediaProbeError("未找到 ffprobe")

    # 使用 JSON 输出避免依赖 FFprobe 的人类可读文本格式。
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise MediaProbeError(result.stderr.strip() or "FFprobe 探测失败")

    raw = json.loads(result.stdout)
    format_info = raw.get("format", {})
    streams = [
        MediaStream(
            index=stream["index"],
            type=stream["codec_type"],
            codec=stream.get("codec_name"),
            duration_ms=_milliseconds(stream.get("duration")),
            width=stream.get("width"),
            height=stream.get("height"),
            frame_rate=_frame_rate(stream.get("avg_frame_rate")),
            sample_rate=int(stream["sample_rate"]) if stream.get("sample_rate") else None,
            channels=stream.get("channels"),
        )
        for stream in raw.get("streams", [])
    ]
    stat = path.stat()
    return MediaInfo(
        path=path,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        duration_ms=_milliseconds(format_info.get("duration")),
        format_name=format_info.get("format_name"),
        streams=streams,
    )
