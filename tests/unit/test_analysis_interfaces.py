from pathlib import Path

import pytest
from pydantic import ValidationError

from video_agent.analysis.interfaces import (
    CapabilityUnavailableError,
    TranscriptSpan,
    UnavailableTranscriber,
    UnavailableVisualAnalyzer,
    VisualObservation,
)


def test_standardized_analysis_results_are_strict() -> None:
    """验证标准化转录与视觉结果拒绝越界值和额外字段。"""
    span = TranscriptSpan(start_ms=0, end_ms=1000, text="你好", confidence=0.9)
    observation = VisualObservation.model_validate(
        {
            "summary": "室内访谈",
            "tags": [{"name": "人物", "source": "vision-model", "confidence": 0.8}],
            "confidence": 0.75,
        }
    )

    assert span.text == "你好"
    assert observation.tags[0].source == "vision-model"
    with pytest.raises(ValidationError):
        TranscriptSpan(start_ms=1000, end_ms=1000, text="无效")
    with pytest.raises(ValidationError):
        VisualObservation.model_validate(
            {"summary": "场景", "tags": [], "confidence": 0.5, "path": "secret.jpg"}
        )


def test_unavailable_implementations_raise_instead_of_returning_empty_results() -> None:
    """验证默认不可用实现明确抛错而不是伪造空分析结果。"""
    with pytest.raises(CapabilityUnavailableError, match="未配置"):
        UnavailableTranscriber().transcribe(Path("audio.wav"))
    with pytest.raises(CapabilityUnavailableError, match="未配置"):
        UnavailableVisualAnalyzer().analyze_keyframe(b"image")
