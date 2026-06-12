from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_agent.analysis import MaterialSegment, SegmentKind


def test_material_segment_rejects_invalid_range_and_extra_fields() -> None:
    """验证可信片段模型拒绝无效时间边界和未知字段。"""
    with pytest.raises(ValidationError, match="结束时间"):
        MaterialSegment(
            id="segment_1",
            project_id="project_1",
            material_id="material_1",
            index=0,
            kind=SegmentKind.SHOT,
            start_ms=1000,
            end_ms=1000,
        )

    with pytest.raises(ValidationError, match="extra"):
        MaterialSegment.model_validate(
            {
                "id": "segment_1",
                "project_id": "project_1",
                "material_id": "material_1",
                "index": 0,
                "kind": "shot",
                "start_ms": 0,
                "end_ms": 1000,
                "unknown": "不应接受未知字段",
            }
        )


def test_material_segment_accepts_transcript_and_visual_results() -> None:
    """验证素材片段保存转录文本和带来源、置信度的视觉结果。"""
    segment = MaterialSegment.model_validate(
        {
            "id": "segment_1",
            "project_id": "project_1",
            "material_id": "material_1",
            "index": 0,
            "kind": "shot",
            "start_ms": 0,
            "end_ms": 1000,
            "transcript": "你好",
            "visual_summary": "室内访谈",
            "visual_confidence": 0.9,
            "labels": [{"name": "人物", "source": "vision-model", "confidence": 0.8}],
        }
    )

    assert segment.transcript == "你好"
    assert segment.labels[0].confidence == 0.8
