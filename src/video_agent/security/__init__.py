"""提供试用版目录权限校验、日志脱敏与安全事件结构。"""

from video_agent.security.events import SafeEvent, make_safe_event, safe_event_jsonl
from video_agent.security.paths import validate_project_directories
from video_agent.security.redaction import REDACTED, redact

__all__ = [
    "REDACTED",
    "SafeEvent",
    "make_safe_event",
    "redact",
    "safe_event_jsonl",
    "validate_project_directories",
]
