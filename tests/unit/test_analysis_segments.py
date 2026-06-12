from __future__ import annotations

from pathlib import Path

from video_agent.analysis import CapabilityStatus, SegmentKind, detect_video_segments, stable_segment_id
from video_agent.analysis import segments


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
