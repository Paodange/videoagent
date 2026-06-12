from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess

import pytest

from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


@dataclass(frozen=True)
class FixedMaterialCase:
    """保存固定素材端到端测试使用的输入与期望结果。"""

    timeline: Timeline
    expected_subtitle: str


def _run_ffmpeg(arguments: list[str]) -> None:
    """执行用于动态生成测试素材的 FFmpeg 命令。

    参数:
        arguments: 传递给 FFmpeg 的参数列表。

    异常:
        RuntimeError: FFmpeg 不可用时抛出。
        subprocess.CalledProcessError: FFmpeg 生成素材失败时抛出。
    """
    if not (ffmpeg := shutil.which("ffmpeg")):
        raise RuntimeError("固定素材端到端测试要求安装 FFmpeg")
    subprocess.run([ffmpeg, "-v", "error", *arguments], check=True, timeout=30)


def _create_color_video(path: Path, color: str) -> None:
    """生成固定尺寸和时长的纯色视频素材。

    参数:
        path: 视频素材输出路径。
        color: FFmpeg 支持的颜色名称。

    异常:
        RuntimeError: FFmpeg 不可用时抛出。
        subprocess.CalledProcessError: 视频生成失败时抛出。
    """
    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=160x120:r=25:d=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(path),
        ]
    )


def _create_audio(path: Path) -> None:
    """生成固定时长的正弦波音频素材。

    参数:
        path: 音频素材输出路径。

    异常:
        RuntimeError: FFmpeg 不可用时抛出。
        subprocess.CalledProcessError: 音频生成失败时抛出。
    """
    _run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=2",
            "-y",
            str(path),
        ]
    )


@pytest.fixture
def fixed_material_case(tmp_path: Path) -> FixedMaterialCase:
    """动态生成固定素材及同时用于预览和剪映导入包的统一时间线。

    参数:
        tmp_path: pytest 提供的临时目录。

    返回:
        包含统一时间线和预期字幕文本的固定测试案例。
    """
    red, blue, audio = tmp_path / "red.mp4", tmp_path / "blue.mp4", tmp_path / "audio.wav"
    _create_color_video(red, "red")
    _create_color_video(blue, "blue")
    _create_audio(audio)
    expected_subtitle = (
        "1\n00:00:00,100 --> 00:00:00,900\nRed clip\n\n"
        "2\n00:00:01,100 --> 00:00:01,900\nBlue clip\n"
    )
    timeline = Timeline(
        id="fixed-material-e2e",
        canvas=Canvas(width=160, height=120, fps=25),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="red",
                        source=red,
                        source_start_ms=250,
                        timeline_start_ms=0,
                        duration_ms=1000,
                    ),
                    Clip(
                        id="blue",
                        source=blue,
                        source_start_ms=500,
                        timeline_start_ms=1000,
                        duration_ms=1000,
                    ),
                ],
            ),
            Track(
                id="audio-main",
                type=TrackType.AUDIO,
                clips=[Clip(id="music", source=audio, timeline_start_ms=0, duration_ms=2000, volume=0.5)],
            ),
            Track(
                id="subtitle-main",
                type=TrackType.SUBTITLE,
                clips=[
                    Clip(id="red-text", text="Red clip", timeline_start_ms=100, duration_ms=800),
                    Clip(id="blue-text", text="Blue clip", timeline_start_ms=1100, duration_ms=800),
                ],
            ),
        ],
    )
    return FixedMaterialCase(timeline=timeline, expected_subtitle=expected_subtitle)
