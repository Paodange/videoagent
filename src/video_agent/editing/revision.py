from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from video_agent.timeline import Clip, Timeline, Track, TrackType


class DeleteClipOperation(BaseModel):
    """描述删除主视频轨片段的修订操作。"""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["delete"]
    clip_id: str = Field(min_length=1)


class MoveClipOperation(BaseModel):
    """描述调整主视频轨片段顺序的修订操作。"""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["move"]
    clip_id: str = Field(min_length=1)
    before_clip_id: str | None = None


class TrimClipOperation(BaseModel):
    """描述调整主视频轨片段源起点和时长的修订操作。"""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["trim"]
    clip_id: str = Field(min_length=1)
    duration_ms: int = Field(gt=0)
    source_start_ms: int | None = Field(default=None, ge=0)


class ReplaceClipOperation(BaseModel):
    """描述使用可信素材片段替换主视频轨片段的修订操作。"""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["replace"]
    clip_id: str = Field(min_length=1)
    segment_id: str = Field(min_length=1)
    duration_ms: int | None = Field(default=None, gt=0)


EditRevisionOperation = Annotated[
    DeleteClipOperation | MoveClipOperation | TrimClipOperation | ReplaceClipOperation,
    Field(discriminator="operation"),
]
_OPERATIONS_ADAPTER = TypeAdapter(list[EditRevisionOperation])


def parse_revision_operations(operations: list[dict]) -> list[EditRevisionOperation]:
    """严格解析剪辑修订操作列表。

    参数:
        operations: MCP 调用方提交的结构化修订操作。

    返回:
        通过严格 Schema 校验的修订操作列表。

    异常:
        ValueError: 操作列表为空或操作结构不合法时抛出。
    """
    if not operations:
        raise ValueError("剪辑修订操作不能为空")
    return _OPERATIONS_ADAPTER.validate_python(operations)


def revise_video_timeline(
    timeline: Timeline,
    operations: list[EditRevisionOperation],
    replacement_clips: dict[str, Clip],
    timeline_id: str,
) -> Timeline:
    """对连续视频时间线应用受控修订，并同步调整关联字幕。

    参数:
        timeline: 待修订的原始统一时间线。
        operations: 已通过严格校验的修订操作。
        replacement_clips: 以可信片段 ID 为键的替换片段模板。
        timeline_id: 新时间线 ID。

    返回:
        应用全部操作后的新统一时间线。

    异常:
        ValueError: 时间线结构、片段 ID、替换片段或裁剪范围不合法时抛出。
    """
    video_tracks = [track for track in timeline.tracks if track.type == TrackType.VIDEO]
    subtitle_tracks = [track for track in timeline.tracks if track.type == TrackType.SUBTITLE]
    unsupported_tracks = [
        track
        for track in timeline.tracks
        if track.type not in {TrackType.VIDEO, TrackType.SUBTITLE} and track.clips
    ]
    if len(video_tracks) != 1 or len(subtitle_tracks) > 1 or unsupported_tracks:
        raise ValueError("剪辑修订仅支持单视频轨及可选的单字幕轨")
    clips = sorted(video_tracks[0].clips, key=lambda clip: clip.timeline_start_ms)
    subtitles_by_clip = _associate_subtitles(clips, subtitle_tracks[0].clips if subtitle_tracks else [])

    for operation in operations:
        indexes = {clip.id: index for index, clip in enumerate(clips)}
        if operation.clip_id not in indexes:
            raise ValueError(f"待修订片段不存在: {operation.clip_id}")
        index = indexes[operation.clip_id]
        if isinstance(operation, DeleteClipOperation):
            removed = clips.pop(index)
            subtitles_by_clip.pop(removed.id, None)
        elif isinstance(operation, MoveClipOperation):
            clip = clips.pop(index)
            if operation.before_clip_id is None:
                clips.append(clip)
            else:
                if operation.before_clip_id == operation.clip_id:
                    raise ValueError("片段不能移动到自身之前")
                destination = next(
                    (
                        position
                        for position, item in enumerate(clips)
                        if item.id == operation.before_clip_id
                    ),
                    None,
                )
                if destination is None:
                    raise ValueError(f"移动目标片段不存在: {operation.before_clip_id}")
                clips.insert(destination, clip)
        elif isinstance(operation, TrimClipOperation):
            clip = clips[index]
            source_start_ms = (
                operation.source_start_ms
                if operation.source_start_ms is not None
                else clip.source_start_ms
            )
            if (
                clip.source_duration_ms is not None
                and source_start_ms + operation.duration_ms
                > clip.source_start_ms + clip.source_duration_ms
            ):
                raise ValueError(f"修订裁剪范围越过片段可用源范围: {clip.id}")
            relative_start_ms = source_start_ms - clip.source_start_ms
            subtitles_by_clip[clip.id] = _trim_subtitles(
                subtitles_by_clip[clip.id], relative_start_ms, operation.duration_ms
            )
            clips[index] = clip.model_copy(
                update={
                    "source_start_ms": source_start_ms,
                    "source_duration_ms": operation.duration_ms,
                    "duration_ms": operation.duration_ms,
                }
            )
        else:
            replacement = replacement_clips.get(operation.segment_id)
            if replacement is None:
                raise ValueError(f"可信替换片段不存在: {operation.segment_id}")
            if (
                operation.duration_ms is not None
                and operation.duration_ms > replacement.duration_ms
            ):
                raise ValueError(f"替换时长越过可信片段范围: {operation.segment_id}")
            duration_ms = operation.duration_ms or replacement.duration_ms
            subtitles_by_clip[operation.clip_id] = []
            clips[index] = replacement.model_copy(
                update={
                    "id": operation.clip_id,
                    "source_duration_ms": duration_ms,
                    "duration_ms": duration_ms,
                }
            )

    if not clips:
        raise ValueError("修订后主视频轨不能为空")
    start = 0
    contiguous = []
    contiguous_subtitles = []
    for clip in clips:
        contiguous.append(clip.model_copy(update={"timeline_start_ms": start}))
        contiguous_subtitles.extend(
            subtitle.model_copy(
                update={"timeline_start_ms": start + subtitle.timeline_start_ms}
            )
            for subtitle in subtitles_by_clip[clip.id]
        )
        start += clip.duration_ms
    tracks = [Track(id=video_tracks[0].id, type=TrackType.VIDEO, clips=contiguous)]
    if subtitle_tracks:
        tracks.append(
            Track(
                id=subtitle_tracks[0].id,
                type=TrackType.SUBTITLE,
                clips=contiguous_subtitles,
            )
        )
    return Timeline(
        id=timeline_id,
        canvas=timeline.canvas,
        tracks=tracks,
    )


def _associate_subtitles(
    video_clips: list[Clip], subtitle_clips: list[Clip]
) -> dict[str, list[Clip]]:
    """把字幕绑定到重叠最多的视频片段，并转换为片段内相对时间。

    参数:
        video_clips: 按时间排序的视频片段。
        subtitle_clips: 待绑定的字幕片段。

    返回:
        以视频片段 ID 为键、相对时间字幕列表为值的映射。

    异常:
        ValueError: 字幕未与任何视频片段重叠时抛出。
    """
    associated: dict[str, list[Clip]] = {clip.id: [] for clip in video_clips}
    for subtitle in subtitle_clips:
        overlaps = [
            (
                min(video.timeline_end_ms, subtitle.timeline_end_ms)
                - max(video.timeline_start_ms, subtitle.timeline_start_ms),
                video,
            )
            for video in video_clips
        ]
        overlap_ms, owner = max(overlaps, key=lambda item: item[0], default=(0, None))
        if owner is None or overlap_ms <= 0:
            raise ValueError(f"字幕未落在任何视频片段内: {subtitle.id}")
        relative_start_ms = max(subtitle.timeline_start_ms, owner.timeline_start_ms)
        relative_end_ms = min(subtitle.timeline_end_ms, owner.timeline_end_ms)
        associated[owner.id].append(
            subtitle.model_copy(
                update={
                    "timeline_start_ms": relative_start_ms - owner.timeline_start_ms,
                    "duration_ms": relative_end_ms - relative_start_ms,
                }
            )
        )
    return associated


def _trim_subtitles(
    subtitles: list[Clip], relative_start_ms: int, duration_ms: int
) -> list[Clip]:
    """按视频的新保留区间裁剪关联字幕并重置相对时间。

    参数:
        subtitles: 使用视频片段内相对时间的字幕列表。
        relative_start_ms: 新视频源起点相对原片段源起点的偏移。
        duration_ms: 新视频片段时长。

    返回:
        仍与保留区间重叠的字幕列表。
    """
    end_ms = relative_start_ms + duration_ms
    trimmed = []
    for subtitle in subtitles:
        kept_start_ms = max(subtitle.timeline_start_ms, relative_start_ms)
        kept_end_ms = min(subtitle.timeline_end_ms, end_ms)
        if kept_end_ms <= kept_start_ms:
            continue
        trimmed.append(
            subtitle.model_copy(
                update={
                    "timeline_start_ms": kept_start_ms - relative_start_ms,
                    "duration_ms": kept_end_ms - kept_start_ms,
                }
            )
        )
    return trimmed
