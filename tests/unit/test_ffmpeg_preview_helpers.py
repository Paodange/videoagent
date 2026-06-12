from pathlib import Path

from video_agent.adapters.ffmpeg.preview import _filter_path, _srt_time, _write_srt
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def test_srt_time() -> None:
    """验证毫秒能够转换为标准 SRT 时间。"""
    assert _srt_time(3_723_004) == "01:02:03,004"


def test_write_srt(tmp_path: Path) -> None:
    """验证字幕轨能够写入 SRT 文件。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    path = tmp_path / "subtitle.srt"
    timeline = Timeline(
        id="subtitle-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="subtitle-main",
                type=TrackType.SUBTITLE,
                clips=[Clip(id="subtitle", text="你好", timeline_start_ms=100, duration_ms=900)],
            )
        ],
    )

    assert _write_srt(timeline, path)
    assert "00:00:00,100 --> 00:00:01,000" in path.read_text(encoding="utf-8")


def test_filter_path_escapes_windows_drive() -> None:
    """验证 Windows 盘符能够用于 FFmpeg 滤镜表达式。"""
    assert _filter_path(Path("C:/temp/subtitle.srt")).startswith(r"C\:")
