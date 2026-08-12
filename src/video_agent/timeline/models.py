from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


Milliseconds = Annotated[int, Field(ge=0)]


class TrackType(StrEnum):
    """定义统一时间线支持的轨道类型。"""

    VIDEO = "video"
    AUDIO = "audio"
    SUBTITLE = "subtitle"
    IMAGE = "image"


class Canvas(BaseModel):
    """描述输出视频画布。"""

    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0, le=240)


class Clip(BaseModel):
    """描述时间线中的单个媒体或字幕片段。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    source: Path | None = None
    text: str | None = None
    source_start_ms: Milliseconds = 0
    source_duration_ms: Milliseconds | None = None
    timeline_start_ms: Milliseconds
    duration_ms: Milliseconds
    volume: float = Field(default=1.0, ge=0, le=4)
    include_source_audio: bool = Field(
        default=False,
        description="是否在输出中保留媒体源文件的原声音频",
    )

    @model_validator(mode="after")
    def validate_content(self) -> Clip:
        """校验片段具有可渲染内容和有效时长。

        返回:
            校验通过的当前片段。

        异常:
            ValueError: 片段缺少内容或时长无效时抛出。
        """
        if self.source is None and not self.text:
            raise ValueError("clip must define source or text")
        if self.duration_ms == 0:
            raise ValueError("clip duration_ms must be greater than zero")
        if self.source_duration_ms is not None and self.source_duration_ms == 0:
            raise ValueError("clip source_duration_ms must be greater than zero")
        return self

    @property
    def timeline_end_ms(self) -> int:
        """计算片段在时间线中的结束时间。

        返回:
            片段结束时间，单位为毫秒。
        """
        return self.timeline_start_ms + self.duration_ms


class Track(BaseModel):
    """描述包含同类片段的单条时间线轨道。"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    type: TrackType
    clips: list[Clip] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_clip_ids_and_overlaps(self) -> Track:
        """校验轨道内片段 ID 唯一且时间范围不重叠。

        返回:
            校验通过的当前轨道。

        异常:
            ValueError: 存在重复 ID 或片段重叠时抛出。
        """
        ids = [clip.id for clip in self.clips]
        if len(ids) != len(set(ids)):
            raise ValueError(f"track {self.id!r} contains duplicate clip ids")

        ordered = sorted(self.clips, key=lambda clip: clip.timeline_start_ms)
        for previous, current in zip(ordered, ordered[1:], strict=False):
            if current.timeline_start_ms < previous.timeline_end_ms:
                raise ValueError(
                    f"track {self.id!r} contains overlapping clips "
                    f"{previous.id!r} and {current.id!r}"
                )
        return self


class Timeline(BaseModel):
    """描述与具体视频编辑器无关的统一时间线。"""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(default="1.0", min_length=1)
    id: str = Field(min_length=1)
    canvas: Canvas
    tracks: list[Track] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_ids(self) -> Timeline:
        """校验时间线中的轨道 ID 和片段 ID 全局唯一。

        返回:
            校验通过的当前时间线。

        异常:
            ValueError: 存在重复轨道 ID 或片段 ID 时抛出。
        """
        track_ids = [track.id for track in self.tracks]
        if len(track_ids) != len(set(track_ids)):
            raise ValueError("timeline contains duplicate track ids")

        clip_ids = [clip.id for track in self.tracks for clip in track.clips]
        if len(clip_ids) != len(set(clip_ids)):
            raise ValueError("timeline contains duplicate clip ids")
        return self

    @property
    def duration_ms(self) -> int:
        """计算时间线总时长。

        返回:
            最晚结束片段的结束时间，单位为毫秒；空时间线返回 0。
        """
        return max(
            (clip.timeline_end_ms for track in self.tracks for clip in track.clips),
            default=0,
        )
