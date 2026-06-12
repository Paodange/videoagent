from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
from statistics import median

from video_agent.analysis.models import AnalysisCapabilityState, CapabilityStatus, SegmentKind
from video_agent.media.probe import MediaInfo
from video_agent.styles.models import FinishedVideoMetrics


def stable_finished_video_id(project_id: str, relative_path: str) -> str:
    """根据项目和相对路径生成稳定历史成片 ID。

    参数:
        project_id: 历史成片所属项目 ID。
        relative_path: 成片相对于授权历史目录的 POSIX 路径。

    返回:
        不读取文件内容的稳定历史成片 ID。
    """
    digest = sha256(f"{project_id}\0{relative_path}".encode()).hexdigest()
    return f"finished_video_{digest}"


def _quartile(values: list[int], *, upper: bool) -> float:
    """计算有序样本的上下四分位数。

    参数:
        values: 已按升序排列的整数样本。
        upper: 是否计算上四分位数。

    返回:
        使用上下半区中位数得到的四分位数。
    """
    middle = len(values) // 2
    half = values[middle:] if upper else values[:middle]
    if len(values) % 2:
        half = values[middle:] if upper else values[: middle + 1]
    return median(half)


def build_finished_video_metrics(
    video_id: str,
    content_type: str,
    media: MediaInfo,
    boundaries: list[tuple[int, int, SegmentKind]],
    shot_capability: AnalysisCapabilityState,
) -> FinishedVideoMetrics:
    """由可信探测与镜头边界构造历史成片确定性指标。

    参数:
        video_id: 历史成片稳定 ID。
        content_type: 用户指定的内容类型。
        media: FFprobe 返回的媒体技术信息。
        boundaries: 镜头检测返回的时间边界。
        shot_capability: 镜头检测能力执行状态。

    返回:
        可供后续风格学习使用的标准化确定性指标。

    异常:
        ValueError: 视频信息不完整、内容类型为空或镜头检测结果不可信时抛出。
    """
    if not content_type.strip():
        raise ValueError("内容类型不能为空")
    if not media.duration_ms or media.duration_ms <= 0:
        raise ValueError("历史成片缺少有效时长")
    video_stream = next(
        (
            stream
            for stream in media.streams
            if stream.type == "video" and stream.width and stream.height
        ),
        None,
    )
    if video_stream is None:
        raise ValueError("历史成片缺少有效视频画面尺寸")
    if shot_capability.status != CapabilityStatus.AVAILABLE or not boundaries:
        raise ValueError(shot_capability.detail or "镜头检测能力不可用，无法生成真实节奏指标")
    if any(kind != SegmentKind.SHOT or end_ms <= start_ms for start_ms, end_ms, kind in boundaries):
        raise ValueError("镜头检测未返回可信镜头边界，无法生成真实节奏指标")

    durations = sorted(end_ms - start_ms for start_ms, end_ms, _ in boundaries)
    ratio = Fraction(video_stream.width, video_stream.height)
    return FinishedVideoMetrics(
        video_id=video_id,
        content_type=content_type.strip(),
        aspect_ratio=f"{ratio.numerator}:{ratio.denominator}",
        duration_ms=media.duration_ms,
        median_shot_duration_ms=round(median(durations)),
        shot_duration_iqr_ms=round(_quartile(durations, upper=True) - _quartile(durations, upper=False)),
        opening_3s_cut_count=sum(0 < start_ms < 3000 for start_ms, _, _ in boundaries),
    )
