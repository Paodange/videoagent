from pathlib import Path
import subprocess

from video_agent.adapters.ffmpeg import render_preview
from video_agent.media import probe_media
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def _create_color_video(path: Path, color: str) -> None:
    """创建用于集成测试的纯色视频。

    参数:
        path: 测试视频输出路径。
        color: FFmpeg 支持的颜色名称。
    """
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x240:d=1",
            "-c:v",
            "libx264",
            "-y",
            str(path),
        ],
        check=True,
        timeout=30,
    )


def _create_audio(path: Path) -> None:
    """创建用于集成测试的正弦波音频。

    参数:
        path: 测试音频输出路径。
    """
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-y",
            str(path),
        ],
        check=True,
        timeout=30,
    )


def test_render_two_clip_preview(tmp_path: Path) -> None:
    """验证两个视频片段能够渲染为连续预览。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    first, second, output = tmp_path / "first.mp4", tmp_path / "second.mp4", tmp_path / "preview.mp4"
    _create_color_video(first, "red")
    _create_color_video(second, "blue")
    timeline = Timeline(
        id="preview-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(id="first", source=first, timeline_start_ms=0, duration_ms=1000),
                    Clip(id="second", source=second, timeline_start_ms=1000, duration_ms=1000),
                ],
            )
        ],
    )

    render_preview(timeline, output)

    assert output.is_file()
    assert 1900 <= (probe_media(output).duration_ms or 0) <= 2100


def test_render_preview_with_audio_and_subtitle(tmp_path: Path) -> None:
    """验证背景音频与基础字幕能够写入预览。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video, audio, output = tmp_path / "video.mp4", tmp_path / "audio.wav", tmp_path / "preview.mp4"
    _create_color_video(video, "black")
    _create_audio(audio)
    timeline = Timeline(
        id="audio-subtitle-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[Clip(id="video", source=video, timeline_start_ms=0, duration_ms=1000)],
            ),
            Track(
                id="audio-main",
                type=TrackType.AUDIO,
                clips=[Clip(id="audio", source=audio, timeline_start_ms=0, duration_ms=1000, volume=0.5)],
            ),
            Track(
                id="subtitle-main",
                type=TrackType.SUBTITLE,
                clips=[Clip(id="subtitle", text="Video Agent", timeline_start_ms=100, duration_ms=700)],
            ),
        ],
    )

    render_preview(timeline, output)
    info = probe_media(output)

    assert output.is_file()
    assert {stream.type for stream in info.streams} == {"video", "audio"}
    assert 900 <= (info.duration_ms or 0) <= 1100
