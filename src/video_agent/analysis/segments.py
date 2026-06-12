from __future__ import annotations

from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path

from video_agent.analysis.models import (
    AnalysisCapability,
    AnalysisCapabilityState,
    CapabilityStatus,
    SegmentKind,
)


def stable_segment_id(material_id: str, index: int, start_ms: int, end_ms: int) -> str:
    """根据素材和时间边界生成稳定片段 ID。

    参数:
        material_id: 片段所属素材的稳定 ID。
        index: 片段在素材中的顺序序号。
        start_ms: 片段开始时间，单位为毫秒。
        end_ms: 片段结束时间，单位为毫秒。

    返回:
        不包含路径字符的稳定片段 ID。
    """
    digest = sha256(f"{material_id}\0{index}\0{start_ms}\0{end_ms}".encode()).hexdigest()
    return f"segment_{digest}"


def detect_video_segments(
    path: Path, duration_ms: int
) -> tuple[list[tuple[int, int, SegmentKind]], AnalysisCapabilityState, list[str]]:
    """检测视频镜头，或在能力不可用时诚实回退为整段视频。

    参数:
        path: 待检测的视频文件路径。
        duration_ms: 视频总时长，单位为毫秒。

    返回:
        片段边界、镜头检测能力状态和限制说明。

    异常:
        ValueError: 视频时长不大于零时抛出。
        RuntimeError: PySceneDetect 可用但镜头检测执行失败时抛出。
    """
    if duration_ms <= 0:
        raise ValueError("视频时长必须大于零")
    if find_spec("scenedetect") is None:
        detail = "未安装 PySceneDetect，整段视频仅作为基础片段，不代表镜头切分"
        return (
            [(0, duration_ms, SegmentKind.WHOLE_VIDEO)],
            AnalysisCapabilityState(
                capability=AnalysisCapability.SHOT_DETECTION,
                status=CapabilityStatus.UNAVAILABLE,
                detail=detail,
            ),
            [detail],
        )

    try:
        from scenedetect import ContentDetector, SceneManager, open_video

        video = open_video(str(path))
        manager = SceneManager()
        manager.add_detector(ContentDetector())
        manager.detect_scenes(video)
        scenes = manager.get_scene_list(start_in_scene=True)
        segments = [
            (
                max(0, round(start.get_seconds() * 1000)),
                min(duration_ms, round(end.get_seconds() * 1000)),
                SegmentKind.SHOT,
            )
            for start, end in scenes
            if end.get_seconds() > start.get_seconds()
        ]
    except Exception as error:
        raise RuntimeError(f"PySceneDetect 镜头检测失败: {error}") from error
    if not segments:
        segments = [(0, duration_ms, SegmentKind.SHOT)]
    return (
        segments,
        AnalysisCapabilityState(
            capability=AnalysisCapability.SHOT_DETECTION,
            status=CapabilityStatus.AVAILABLE,
            detail="使用 PySceneDetect 建立镜头片段",
        ),
        [],
    )


def sample_keyframe_positions(start_ms: int, end_ms: int) -> list[int]:
    """按采样策略返回片段内关键帧抽取时间点列表。

    时长小于 2000ms 返回单个中点；否则返回 25%、50%、75% 三个时间点。

    参数:
        start_ms: 片段开始时间，单位为毫秒。
        end_ms: 片段结束时间，单位为毫秒。

    返回:
        片段内的关键帧时间点列表，元素为毫秒整数。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    if end_ms <= start_ms:
        raise ValueError("end_ms 必须大于 start_ms")
    duration = end_ms - start_ms
    if duration < 2000:
        return [start_ms + duration // 2]
    return [
        start_ms + duration // 4,
        start_ms + duration // 2,
        start_ms + 3 * duration // 4,
    ]
