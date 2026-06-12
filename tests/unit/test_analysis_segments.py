from __future__ import annotations

from pathlib import Path

import pytest

from video_agent.analysis import CapabilityStatus, SegmentKind, detect_video_segments, stable_segment_id
from video_agent.analysis import segments
from video_agent.analysis.segments import sample_keyframe_positions


def test_stable_segment_id_depends_on_material_and_boundaries() -> None:
    """验证片段 ID 对相同素材和边界保持稳定。"""
    first = stable_segment_id("material_1", 0, 0, 1000)

    assert first == stable_segment_id("material_1", 0, 0, 1000)
    assert first != stable_segment_id("material_1", 0, 0, 2000)


def test_detection_fallback_is_honest_without_pyscenedetect(monkeypatch) -> None:
    """验证缺少 PySceneDetect 时仅建立整段视频并声明能力不可用。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setattr(segments, "find_spec", lambda name: None)

    boundaries, capability, limitations = detect_video_segments(Path("video.mp4"), 3000)

    assert boundaries == [(0, 3000, SegmentKind.WHOLE_VIDEO)]
    assert capability.status == CapabilityStatus.UNAVAILABLE
    assert "不代表镜头切分" in capability.detail
    assert limitations == [capability.detail]


def test_sample_short_shot_returns_single_midpoint() -> None:
    """验证时长小于 2000ms 的片段只返回中点一帧。"""
    assert sample_keyframe_positions(0, 1999) == [999]


def test_sample_exactly_2000ms_returns_three_frames() -> None:
    """验证时长恰好 2000ms 的片段返回 25/50/75 三帧。"""
    assert sample_keyframe_positions(0, 2000) == [500, 1000, 1500]


def test_sample_long_shot_returns_three_frames() -> None:
    """验证时长大于 2000ms 的片段返回 25/50/75 三帧。"""
    assert sample_keyframe_positions(0, 4000) == [1000, 2000, 3000]


def test_sample_non_zero_start_offsets_correctly() -> None:
    """验证非零起始时间的片段时间点被正确偏移。"""
    assert sample_keyframe_positions(1000, 5000) == [2000, 3000, 4000]


def test_sample_equal_boundaries_raise() -> None:
    """验证起止时间相等时抛出 ValueError。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    with pytest.raises(ValueError, match="end_ms"):
        sample_keyframe_positions(1000, 1000)


def test_sample_end_before_start_raises() -> None:
    """验证结束时间早于起始时间时抛出 ValueError。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    with pytest.raises(ValueError, match="end_ms"):
        sample_keyframe_positions(2000, 1000)
