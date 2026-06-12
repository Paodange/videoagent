from __future__ import annotations

from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalysisAdapterError(RuntimeError):
    """表示可选分析适配器无法完成可信分析。"""


class CapabilityUnavailableError(AnalysisAdapterError):
    """表示调用方请求的可选分析能力当前不可用。"""


class TranscriptSpan(BaseModel):
    """描述转录文本中具有明确时间边界的片段。"""

    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def validate_time_range(self) -> TranscriptSpan:
        """校验转录片段结束时间晚于开始时间。

        返回:
            时间边界合法的当前转录片段。

        异常:
            ValueError: 结束时间不晚于开始时间时抛出。
        """
        if self.end_ms <= self.start_ms:
            raise ValueError("转录片段结束时间必须晚于开始时间")
        return self


class VisualTag(BaseModel):
    """描述具有明确来源和置信度的视觉标签。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


class VisualObservation(BaseModel):
    """描述关键帧（单张或多张）的标准化视觉观察结果。"""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    tags: list[VisualTag]
    confidence: float = Field(ge=0, le=1)
    shot_size: Literal["close_up", "medium", "wide", "aerial"] | None = None
    emotion: Literal["happy", "sad", "tense", "calm", "neutral"] | None = None
    color_mood: Literal["warm", "cool", "neutral", "dark"] | None = None
    camera_movement: Literal["static", "zoom_in", "zoom_out", "pan", "handheld"] | None = None
    scene_type: Literal["indoor", "outdoor", "studio", "nature"] | None = None


class Transcriber(Protocol):
    """定义可选语音转录能力的领域接口。"""

    def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
        """转录本地音视频文件。

        参数:
            media_path: 待转录的本地音视频文件路径。

        返回:
            按时间顺序排列的标准化转录片段。

        异常:
            CapabilityUnavailableError: 转录能力未配置或依赖不可用时抛出。
            AnalysisAdapterError: 转录执行失败或结果不可信时抛出。
        """
        ...


class VisualAnalyzer(Protocol):
    """定义关键帧视觉分析能力的领域接口。"""

    def analyze_keyframe(
        self, keyframe: bytes | str | list[bytes], media_type: str = "image/jpeg"
    ) -> VisualObservation:
        """分析关键帧字节、base64 字符串、data URL 或多图字节列表。

        参数:
            keyframe: 图片原始字节、base64 字符串、图片 data URL，或按时序排列的多张帧字节列表。
            media_type: 原始字节或裸 base64 字符串对应的图片 MIME 类型。

        返回:
            严格校验后的视觉观察结果。

        异常:
            CapabilityUnavailableError: 视觉分析能力未配置时抛出。
            AnalysisAdapterError: 输入、模型调用或模型结果不符合协议时抛出。
        """
        ...


class UnavailableTranscriber:
    """明确声明转录能力不可用的默认实现。"""

    def __init__(self, reason: str = "转录能力未配置") -> None:
        """初始化不可用转录器。

        参数:
            reason: 能力不可用的明确原因。
        """
        self._reason = reason

    def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
        """拒绝转录请求并报告能力不可用。

        参数:
            media_path: 调用方请求转录的媒体路径。

        返回:
            此实现不会返回结果。

        异常:
            CapabilityUnavailableError: 始终抛出并说明不可用原因。
        """
        raise CapabilityUnavailableError(self._reason)


class UnavailableVisualAnalyzer:
    """明确声明视觉分析能力不可用的默认实现。"""

    def __init__(self, reason: str = "视觉分析能力未配置") -> None:
        """初始化不可用视觉分析器。

        参数:
            reason: 能力不可用的明确原因。
        """
        self._reason = reason

    def analyze_keyframe(
        self, keyframe: bytes | str | list[bytes], media_type: str = "image/jpeg"
    ) -> VisualObservation:
        """拒绝视觉分析请求并报告能力不可用。

        参数:
            keyframe: 调用方请求分析的图片输入（字节、base64 或多图列表）。
            media_type: 图片 MIME 类型。

        返回:
            此实现不会返回结果。

        异常:
            CapabilityUnavailableError: 始终抛出并说明不可用原因。
        """
        raise CapabilityUnavailableError(self._reason)
