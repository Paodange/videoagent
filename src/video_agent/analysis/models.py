from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalysisCapability(StrEnum):
    """定义素材分析可声明的能力。"""

    SHOT_DETECTION = "shot_detection"
    KEYFRAME_EXTRACTION = "keyframe_extraction"
    TRANSCRIPTION = "transcription"
    VISUAL_ANALYSIS = "visual_analysis"
    RETRIEVAL = "retrieval"


class CapabilityStatus(StrEnum):
    """定义分析能力的可信执行状态。"""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_IMPLEMENTED = "not_implemented"
    FAILED = "failed"


class MaterialAnalysisStatus(StrEnum):
    """定义单素材分析的最终状态。"""

    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class SegmentKind(StrEnum):
    """定义素材片段的可信来源类型。"""

    SHOT = "shot"
    WHOLE_VIDEO = "whole_video"


class LabelSource(StrEnum):
    """定义素材标签的来源。"""

    SYSTEM = "system"
    USER = "user"


class AnalysisCapabilityState(BaseModel):
    """记录单项分析能力的状态和限制说明。"""

    model_config = ConfigDict(extra="forbid")

    capability: AnalysisCapability
    status: CapabilityStatus
    detail: str | None = None


class MaterialLabel(BaseModel):
    """记录带有明确来源的素材标签。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)


class MaterialSegment(BaseModel):
    """描述素材中具有明确时间边界的可信片段。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    material_id: str
    index: int = Field(ge=0)
    kind: SegmentKind
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    keyframe_path: str | None = None
    transcript: str | None = None
    visual_summary: str | None = None
    visual_confidence: float | None = Field(default=None, ge=0, le=1)
    labels: list[MaterialLabel] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_time_range(self) -> MaterialSegment:
        """校验片段结束时间晚于开始时间。

        返回:
            时间边界合法的当前片段。

        异常:
            ValueError: 片段结束时间不晚于开始时间时抛出。
        """
        if self.end_ms <= self.start_ms:
            raise ValueError("片段结束时间必须晚于开始时间")
        return self


class MaterialAnalysis(BaseModel):
    """记录单个素材的可信分析结果与能力限制。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    material_id: str
    relative_path: str
    size_bytes: int = Field(ge=0)
    mtime_ns: int = Field(ge=0)
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    analysis_signature: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    cache_hit: bool = False
    status: MaterialAnalysisStatus
    capabilities: list[AnalysisCapabilityState]
    segment_ids: list[str]
    limitations: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    analyzed_at: str


class AnalysisReport(BaseModel):
    """汇总一次项目素材分析任务的结果。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    total: int = Field(ge=0)
    analyzed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    reused: int = Field(default=0, ge=0)
    failed: int = Field(ge=0)
    material_analysis_ids: list[str]
    failures: list[dict[str, str]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    updated_at: str
