from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = re.compile(
    r"(^key$|api[_-]?key|authorization|bearer|token|secret|password|credential|prompt|response)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_ASSIGNED_KEY = re.compile(
    r"(?i)\b(?:api[_-]?key|key|token|secret|password)\s*[:=]\s*[^\s,;]+"
)
_KEY = re.compile(
    r"(?i)\b(?:sk|api|key|token|secret)[_-][A-Za-z0-9_-]{12,}\b|"
    r"\b[A-Za-z0-9+/]{32,}={0,2}\b"
)
_WINDOWS_PATH = re.compile(r"(?i)(?<![\w])(?:[A-Z]:[\\/]|\\\\)[^\s\"'<>|]+")
_POSIX_PATH = re.compile(r"(?<![\w.])/(?:[^/\s\"'<>|]+/)*[^/\s\"'<>|]+")


def _redact_string(value: str) -> str:
    """脱敏字符串中的凭据和绝对路径。

    参数:
        value: 待脱敏字符串。

    返回:
        替换敏感片段后的字符串。
    """
    result = _BEARER.sub(REDACTED, value)
    result = _ASSIGNED_KEY.sub(REDACTED, result)
    result = _KEY.sub(REDACTED, result)
    result = _WINDOWS_PATH.sub(REDACTED, result)
    return _POSIX_PATH.sub(REDACTED, result)


def redact(value: Any) -> Any:
    """递归脱敏日志数据中的敏感字段、凭据和绝对路径。

    参数:
        value: 待脱敏的字典、序列、字符串或普通 JSON 值。

    返回:
        保留原有容器结构的脱敏副本。
    """
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if _SENSITIVE_KEYS.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value
