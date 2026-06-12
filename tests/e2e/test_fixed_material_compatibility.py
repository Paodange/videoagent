from __future__ import annotations

import json
from pathlib import Path

from video_agent.adapters.ffmpeg import render_preview
from video_agent.adapters.jianying import prepare_import_package
from video_agent.media import MediaInfo, probe_media

from conftest import FixedMaterialCase


def _assert_duration(info: MediaInfo, expected_ms: int, tolerance_ms: int = 120) -> None:
    """断言媒体总时长位于允许误差内。

    参数:
        info: FFprobe 返回的媒体信息。
        expected_ms: 预期媒体时长，单位为毫秒。
        tolerance_ms: 编解码和容器允许产生的时长误差，单位为毫秒。
    """
    assert info.duration_ms is not None
    assert abs(info.duration_ms - expected_ms) <= tolerance_ms


def _assert_video_canvas(info: MediaInfo, width: int, height: int) -> None:
    """断言媒体包含符合画布尺寸的视频流。

    参数:
        info: FFprobe 返回的媒体信息。
        width: 预期视频宽度。
        height: 预期视频高度。
    """
    video = next(stream for stream in info.streams if stream.type == "video")
    assert (video.width, video.height) == (width, height)


def test_fixed_material_preview_and_jianying_package_are_compatible(
    tmp_path: Path, fixed_material_case: FixedMaterialCase
) -> None:
    """验证同一固定素材时间线生成的预览与剪映导入包保持兼容。

    参数:
        tmp_path: pytest 提供的临时目录。
        fixed_material_case: 动态生成的固定素材测试案例。
    """
    timeline = fixed_material_case.timeline
    preview = render_preview(timeline, tmp_path / "preview.mp4")
    package = prepare_import_package(timeline, tmp_path / "jianying-package")
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))

    preview_info = probe_media(preview)
    _assert_duration(preview_info, 2000)
    _assert_video_canvas(preview_info, 160, 120)
    assert {stream.type for stream in preview_info.streams} == {"video", "audio"}

    assert manifest["timeline_id"] == timeline.id
    assert manifest["canvas"] == {"width": 160, "height": 120, "fps": 25.0}
    assert manifest["duration_ms"] == 2000
    assert [clip["id"] for clip in manifest["video_clips"]] == ["red", "blue"]
    assert [clip["file"] for clip in manifest["video_clips"]] == ["video/001-red.mp4", "video/002-blue.mp4"]
    assert [clip["timeline_start_ms"] for clip in manifest["video_clips"]] == [0, 1000]
    assert [clip["duration_ms"] for clip in manifest["video_clips"]] == [1000, 1000]
    assert all(
        current["timeline_start_ms"] == previous["timeline_start_ms"] + previous["duration_ms"]
        for previous, current in zip(manifest["video_clips"], manifest["video_clips"][1:], strict=False)
    )

    for clip in manifest["video_clips"]:
        clip_info = probe_media(package / clip["file"])
        _assert_duration(clip_info, clip["duration_ms"])
        _assert_video_canvas(clip_info, 160, 120)
        assert {stream.type for stream in clip_info.streams} == {"video"}

    base_info = probe_media(package / manifest["base_video"]["file"])
    audio_info = probe_media(package / manifest["audio"]["file"])
    _assert_duration(base_info, 2000)
    _assert_duration(audio_info, 2000)
    _assert_video_canvas(base_info, 160, 120)
    assert {stream.type for stream in base_info.streams} == {"video"}
    assert {stream.type for stream in audio_info.streams} == {"audio"}
    assert (package / manifest["subtitle"]["file"]).read_text(encoding="utf-8") == (
        fixed_material_case.expected_subtitle
    )
