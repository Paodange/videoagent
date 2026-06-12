from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from video_agent.security.redaction import redact


class SafeEvent(BaseModel):
    """表示可安全写入本地 JSONL 诊断日志的结构化事件。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    timestamp: datetime
    event: str = Field(min_length=1)
    error_code: str | None = None
    task_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details", mode="before")
    @classmethod
    def redact_details(cls, details: Any) -> Any:
        """确保直接构造事件时详情也会经过递归脱敏。

        参数:
            details: 待写入事件的原始详情。

        返回:
            递归脱敏后的事件详情。
        """
        return redact(details)


def make_safe_event(
    event: str,
    *,
    error_code: str | None = None,
    task_id: str | None = None,
    details: dict[str, Any] | None = None,
    timestamp: datetime | None = None,
) -> SafeEvent:
    """创建仅包含脱敏详情的安全日志事件。

    参数:
        event: 稳定的事件名称。
        error_code: 可安全记录的错误码。
        task_id: 可安全记录的任务 ID。
        details: 待递归脱敏的事件详情。
        timestamp: 可选事件时间；缺省时使用当前 UTC 时间。

    返回:
        可安全序列化的结构化事件。
    """
    return SafeEvent(
        timestamp=timestamp or datetime.now(UTC),
        event=event,
        error_code=error_code,
        task_id=task_id,
        details=redact(details or {}),
    )


def safe_event_jsonl(event: SafeEvent) -> str:
    """将安全事件序列化为单行 JSONL 文本。

    参数:
        event: 已完成脱敏的安全事件。

    返回:
        以换行符结尾的单行 JSON 文本。
    """
    return event.model_dump_json(exclude_none=True) + "\n"
