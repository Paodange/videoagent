from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from video_agent.styles.models import FinishedVideoMetrics


class FinishedVideoReport(BaseModel):
    """汇总项目授权历史成片目录的一次确定性分析结果。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    content_type: str = Field(min_length=1)
    total: int = Field(ge=0)
    analyzed: int = Field(ge=0)
    failed: int = Field(ge=0)
    metrics: list[FinishedVideoMetrics]
    failures: list[dict[str, str]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    updated_at: str
