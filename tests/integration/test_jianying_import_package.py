import json
import subprocess
from pathlib import Path

import pytest

from video_agent.adapters.jianying import (
    ImportPackageError,
    import_package,
    prepare_import_package,
)
from video_agent.media import probe_media
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def _create_media(video: Path, audio: Path) -> None:
    """创建剪映导入包测试素材。

    参数:
        video: 测试视频输出路径。
        audio: 测试音频输出路径。
    """
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x240:d=2", "-y", str(video)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-y", str(audio)],
        check=True,
    )


def _create_video_with_audio(path: Path) -> None:
    """创建包含原声音轨的剪映包测试视频。

    参数:
        path: 测试视频输出路径。
    """
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x240:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=660:duration=1",
            "-shortest",
            "-y",
            str(path),
        ],
        check=True,
    )


def test_prepare_import_package(tmp_path: Path) -> None:
    """验证统一时间线能够生成完整剪映导入包。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video, audio, output = tmp_path / "video.mp4", tmp_path / "audio.wav", tmp_path / "package"
    _create_media(video, audio)
    timeline = Timeline(
        id="package-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="video",
                type=TrackType.VIDEO,
                clips=[Clip(id="video", source=video, source_start_ms=500, timeline_start_ms=0, duration_ms=1000)],
            ),
            Track(
                id="audio",
                type=TrackType.AUDIO,
                clips=[Clip(id="audio", source=audio, timeline_start_ms=0, duration_ms=1000, volume=0.5)],
            ),
            Track(
                id="subtitle",
                type=TrackType.SUBTITLE,
                clips=[Clip(id="subtitle", text="你好", timeline_start_ms=100, duration_ms=800)],
            ),
        ],
    )

    prepare_import_package(timeline, output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["video_clips"][0]["file"] == "video/001-video.mp4"
    assert (output / "video-base.mp4").is_file()
    assert (output / "background-audio.wav").is_file()
    assert "你好" in (output / "subtitles.srt").read_text(encoding="utf-8")
    assert 900 <= (probe_media(output / "video" / "001-video.mp4").duration_ms or 0) <= 1100


def test_prepare_import_package_extracts_video_source_audio(tmp_path: Path) -> None:
    """验证剪映包为启用原声的视频生成同步音频文件。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video, output = tmp_path / "source.mp4", tmp_path / "package"
    _create_video_with_audio(video)
    timeline = Timeline(
        id="source-audio-package-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="video",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="video",
                        source=video,
                        timeline_start_ms=0,
                        duration_ms=1000,
                        include_source_audio=True,
                    )
                ],
            )
        ],
    )

    prepare_import_package(timeline, output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert "audio" not in manifest
    assert manifest["version"] == "2.0"
    assert manifest["source_audio_clips"] == [
        {
            "id": "video-source-audio",
            "video_clip_id": "video",
            "file": "audio/001-video-source.wav",
            "timeline_start_ms": 0,
            "duration_ms": 1000,
        }
    ]
    audio = output / manifest["source_audio_clips"][0]["file"]
    info = probe_media(audio)

    assert audio.is_file()
    assert {stream.type for stream in info.streams} == {"audio"}
    assert 900 <= (info.duration_ms or 0) <= 1100


def test_prepare_import_package_keeps_source_audio_per_video_clip(tmp_path: Path) -> None:
    """验证多个视频片段各自生成一一对应的独立原声文件。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video, output = tmp_path / "source.mp4", tmp_path / "package"
    _create_video_with_audio(video)
    timeline = Timeline(
        id="source-audio-clips-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(
                id="video",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="first",
                        source=video,
                        source_start_ms=0,
                        timeline_start_ms=0,
                        duration_ms=500,
                        include_source_audio=True,
                    ),
                    Clip(
                        id="second",
                        source=video,
                        source_start_ms=500,
                        timeline_start_ms=500,
                        duration_ms=500,
                        include_source_audio=True,
                    ),
                ],
            )
        ],
    )

    prepare_import_package(timeline, output)
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))

    assert [item["video_clip_id"] for item in manifest["source_audio_clips"]] == [
        "first",
        "second",
    ]
    assert [item["timeline_start_ms"] for item in manifest["source_audio_clips"]] == [
        0,
        500,
    ]
    assert all((output / item["file"]).is_file() for item in manifest["source_audio_clips"])


def _video_timeline(video: Path, starts: list[int], durations: list[int], tracks: int = 1) -> Timeline:
    """创建用于验证剪映适配器限制的视频时间线。

    参数:
        video: 测试视频素材路径。
        starts: 各视频片段在时间线中的开始时间。
        durations: 各视频片段的持续时间。
        tracks: 需要创建的视频轨数量。

    返回:
        包含指定视频布局的统一时间线。
    """
    clips = [
        Clip(id=f"video-{index}", source=video, timeline_start_ms=start, duration_ms=duration)
        for index, (start, duration) in enumerate(zip(starts, durations, strict=True))
    ]
    return Timeline(
        id="layout-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[
            Track(id=f"video-track-{index}", type=TrackType.VIDEO, clips=clips if index == 0 else [])
            for index in range(tracks)
        ],
    )


def _overlapping_video_timeline(video: Path) -> Timeline:
    """创建绕过领域校验的重叠视频时间线，用于验证适配器防线。

    参数:
        video: 测试视频素材路径。

    返回:
        包含重叠视频片段的统一时间线。
    """
    clips = [
        Clip(id="video-1", source=video, timeline_start_ms=0, duration_ms=1000),
        Clip(id="video-2", source=video, timeline_start_ms=500, duration_ms=1000),
    ]
    track = Track.model_construct(id="video-track", type=TrackType.VIDEO, clips=clips)
    return Timeline.model_construct(
        id="overlap-test",
        canvas=Canvas(width=320, height=240, fps=25),
        tracks=[track],
    )


@pytest.mark.parametrize(
    ("timeline_factory", "message"),
    [
        (lambda video: _video_timeline(video, [0], [1000], tracks=2), "单条视频轨"),
        (lambda video: _video_timeline(video, [], []), "至少包含一个视频片段"),
        (lambda video: _video_timeline(video, [0, 1100], [1000, 1000]), "空隙"),
        (_overlapping_video_timeline, "重叠"),
    ],
)
def test_prepare_import_package_rejects_unsupported_video_layout(
    tmp_path: Path, timeline_factory, message: str
) -> None:
    """验证第一版导入包明确拒绝会改变语义的视频布局。

    参数:
        tmp_path: pytest 提供的临时目录。
        timeline_factory: 创建待验证时间线的函数。
        message: 预期错误信息片段。
    """
    video = tmp_path / "video.mp4"
    video.touch()

    with pytest.raises(ImportPackageError, match=message):
        prepare_import_package(timeline_factory(video), tmp_path / "package")


def test_prepare_import_package_cleans_partial_output_after_ffmpeg_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 FFmpeg 中途失败后不保留目标目录或临时半成品。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的动态替换工具。
    """
    video, output = tmp_path / "video.mp4", tmp_path / "package"
    video.touch()
    calls = 0

    def fail_during_ffmpeg(arguments: list[str]) -> None:
        """模拟 FFmpeg 首次产出文件、第二次执行失败。

        参数:
            arguments: FFmpeg 命令参数。

        异常:
            ImportPackageError: 第二次调用时模拟执行失败。
        """
        nonlocal calls
        calls += 1
        Path(arguments[-1]).touch()
        if calls == 2:
            raise ImportPackageError("模拟 FFmpeg 失败")

    monkeypatch.setattr(import_package, "_run_ffmpeg", fail_during_ffmpeg)

    with pytest.raises(ImportPackageError, match="模拟 FFmpeg 失败"):
        prepare_import_package(_video_timeline(video, [0], [1000]), output)

    assert not output.exists()
    assert not list(tmp_path.glob(".package-*"))


def test_prepare_import_package_rejects_existing_output(tmp_path: Path) -> None:
    """验证目标目录存在时导入包生成会明确拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    output = tmp_path / "package"
    output.mkdir()

    with pytest.raises(ImportPackageError, match="导入包目录已存在"):
        prepare_import_package(_video_timeline(tmp_path / "video.mp4", [0], [1000]), output)
