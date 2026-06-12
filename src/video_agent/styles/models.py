from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StyleDimension(StrEnum):
    """定义首版个人风格画像支持的维度。"""

    ASPECT_RATIO = "aspect_ratio"
    TARGET_DURATION = "target_duration"
    TYPICAL_SHOT_DURATION = "typical_shot_duration"
    SHOT_RHYTHM = "shot_rhythm"
    OPENING_RHYTHM = "opening_rhythm"
    SUBTITLE = "subtitle"
    MUSIC = "music"
    TRANSITION = "transition"
    COLOR = "color"


class StyleRuleStatus(StrEnum):
    """定义风格规则的可信状态。"""

    OBSERVATION = "observation"
    TENTATIVE = "tentative"
    ACTIVE = "active"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"


class EvidenceSource(StrEnum):
    """定义风格证据的来源。"""

    DETERMINISTIC = "deterministic"
    USER = "user"


class FinishedVideoMetrics(BaseModel):
    """描述用于学习风格的标准化历史成片指标。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    video_id: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    aspect_ratio: str = Field(min_length=1)
    duration_ms: int = Field(gt=0)
    median_shot_duration_ms: int = Field(gt=0)
    shot_duration_iqr_ms: int = Field(ge=0)
    opening_3s_cut_count: int = Field(ge=0)


class StyleEvidence(BaseModel):
    """记录可追溯到单条历史成片的风格证据。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    finished_video_id: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    dimension: StyleDimension
    observed_value: dict[str, Any]
    source: EvidenceSource
    confidence: float = Field(ge=0, le=1)
    limitations: tuple[str, ...] = ()


class StyleRule(BaseModel):
    """描述由多条历史成片证据支持的风格规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    dimension: StyleDimension
    status: StyleRuleStatus
    value: dict[str, Any]
    confidence: float = Field(ge=0, le=1)
    evidence_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    user_overridden: bool = False


class StyleProfileVersion(BaseModel):
    """描述不可变且可版本化的个人风格画像。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    profile_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    version: int = Field(gt=0)
    rules: tuple[StyleRule, ...]
    evidence: tuple[StyleEvidence, ...]
    source_video_ids: tuple[str, ...]
    created_reason: str = Field(min_length=1)
