from __future__ import annotations

import json
from datetime import UTC, datetime

from video_agent.security import (
    REDACTED,
    SafeEvent,
    make_safe_event,
    redact,
    safe_event_jsonl,
)


def test_redact_recursively_removes_keys_bearer_secrets_and_paths() -> None:
    """验证递归脱敏处理敏感字段、Bearer、疑似密钥和中英文绝对路径。"""
    value = {
        "task_id": "task_123",
        "error_code": "MODEL_TIMEOUT",
        "api_key": "sk-abcdefghijklmnopqrstuvwxyz",
        "nested": [
            "Authorization: Bearer abc.def-123",
            "Key=plain-text-secret",
            r"读取 C:\客户甲\私密素材\采访.mp4 失败",
            "读取 /home/创作者/秘密素材/采访.mp4 失败",
            {
                "Key": "plain-text-secret",
                "secret": "abcdefghijklmnopqrstuvwxyz0123456789",
                "safe": "普通信息",
            },
        ],
    }

    result = redact(value)

    assert result["task_id"] == "task_123"
    assert result["error_code"] == "MODEL_TIMEOUT"
    assert result["api_key"] == REDACTED
    assert result["nested"][0] == f"Authorization: {REDACTED}"
    assert result["nested"][1] == REDACTED
    assert result["nested"][2] == f"读取 {REDACTED} 失败"
    assert result["nested"][3] == f"读取 {REDACTED} 失败"
    assert result["nested"][4] == {
        "Key": REDACTED,
        "secret": REDACTED,
        "safe": "普通信息",
    }


def test_safe_event_omits_raw_prompt_and_model_response_and_writes_jsonl() -> None:
    """验证安全事件默认不记录提示词和模型响应原文，并可写为 JSONL。"""
    event = make_safe_event(
        "model.failed",
        error_code="MODEL_TIMEOUT",
        task_id="task_123",
        details={"prompt": "敏感提示", "model_response": "敏感响应", "attempt": 2},
        timestamp=datetime(2026, 6, 11, tzinfo=UTC),
    )

    line = safe_event_jsonl(event)
    payload = json.loads(line)

    assert line.endswith("\n")
    assert payload["error_code"] == "MODEL_TIMEOUT"
    assert payload["task_id"] == "task_123"
    assert payload["details"] == {
        "prompt": REDACTED,
        "model_response": REDACTED,
        "attempt": 2,
    }


def test_direct_safe_event_construction_also_redacts_details() -> None:
    """验证直接构造安全事件也不会绕过详情脱敏。"""
    event = SafeEvent(
        timestamp=datetime(2026, 6, 11, tzinfo=UTC),
        event="model.completed",
        details={"response": "敏感响应"},
    )

    assert json.loads(safe_event_jsonl(event))["details"] == {"response": REDACTED}
