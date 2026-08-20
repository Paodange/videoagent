from __future__ import annotations

import pytest

from video_agent.editing import (
    NarrativeRole,
    SpeechPassage,
    build_deterministic_narrative_plan,
    deduplicate_passages,
    validate_passage_sequence,
    validate_source_diversity,
)


def _passage(
    passage_id: str,
    text: str,
    start_ms: int,
    *,
    material_id: str = "material-1",
    sentence_ids: tuple[str, ...] | None = None,
    dependency: bool = False,
    confidence: float | None = None,
) -> SpeechPassage:
    """创建叙事规划测试候选。

    参数:
        passage_id: 候选稳定 ID。
        text: 候选原始台词。
        start_ms: 候选原素材开始时间。
        material_id: 候选所属素材 ID。
        sentence_ids: 候选包含的完整句 ID。
        dependency: 候选开头是否依赖上文。
        confidence: 可选转录置信度。

    返回:
        测试用完整句候选。
    """
    return SpeechPassage(
        id=passage_id,
        material_id=material_id,
        sentence_ids=sentence_ids or (f"sentence-{passage_id}",),
        start_ms=start_ms,
        end_ms=start_ms + 1000,
        text=text,
        leading_context_dependency=dependency,
        confidence=confidence,
    )


def test_deduplicate_passages_keeps_highest_quality_exact_repeat() -> None:
    """验证规范化文本重复时保留置信度更高的完整候选。"""
    low = _passage("low", "这个方法很好。", 0, confidence=0.6)
    high = _passage("high", "这个方法很好！", 2000, confidence=0.95)

    result = deduplicate_passages([low, high])

    assert [item.id for item in result.passages] == ["high"]
    assert result.groups[0].kept_passage_id == "high"
    assert result.groups[0].duplicate_passage_ids == ("low",)


def test_deduplicate_passages_keeps_related_but_distinct_evidence() -> None:
    """验证论点和补充例子不会被确定性规则错误去重。"""
    point = _passage("point", "完整句能让视频更自然。", 0)
    example = _passage("example", "例如不要在但是后面突然切断。", 1200)

    result = deduplicate_passages([point, example])

    assert [item.id for item in result.passages] == ["point", "example"]
    assert result.groups == ()


def test_deduplicate_passages_merges_highly_similar_rephrasing() -> None:
    """验证只有少量语气词差异的近似复述不会同时进入候选。"""
    first = _passage("first", "我们团队为每位新人提供完整成长路径。", 0, confidence=0.7)
    better = _passage("better", "我们团队会为每位新人提供完整的成长路径。", 2000, confidence=0.95)

    result = deduplicate_passages([first, better])

    assert [item.id for item in result.passages] == ["better"]
    assert result.groups[0].duplicate_passage_ids == ("first",)


def test_validate_sequence_rejects_leading_dependency() -> None:
    """验证悬空承接句不能成为全片第一个候选。

    异常:
        ValueError: 第一个候选依赖上文时抛出。
    """
    with pytest.raises(ValueError, match="依赖上文"):
        validate_passage_sequence([_passage("dependent", "但是还不够。", 0, dependency=True)])


def test_validate_sequence_rejects_reused_sentence() -> None:
    """验证规划不能通过重叠候选重复使用同一句。

    异常:
        ValueError: 不同候选复用完整句时抛出。
    """
    passages = [
        _passage("one", "第一句。", 0, sentence_ids=("sentence-1",)),
        _passage("pair", "第一句。第二句。", 0, sentence_ids=("sentence-1", "sentence-2")),
    ]

    with pytest.raises(ValueError, match="重复使用"):
        validate_passage_sequence(passages)


def test_validate_source_diversity_rejects_single_source_monopoly() -> None:
    """验证存在其他素材来源时，较长方案不能全部选自同一视频。

    异常:
        ValueError: 四个已选槽位全部来自同一素材时抛出。
    """
    selected = [
        _passage(f"one-{index}", f"来源一观点{index}。", index * 1000)
        for index in range(4)
    ]
    available = [*selected, _passage("other", "来源二也有可用观点。", 0, material_id="material-2")]

    with pytest.raises(ValueError, match="来源多样性"):
        validate_source_diversity(selected, available)


def test_deterministic_plan_uses_complete_non_duplicate_passages() -> None:
    """验证确定性计划按完整候选生成开场、观点和结尾槽位。"""
    passages = [
        _passage("hook", "为什么很多混剪看起来很乱？", 0),
        _passage("point", "因为它只匹配关键词，没有保护完整句。", 1200),
        _passage("repeat", "因为它只匹配关键词没有保护完整句！", 2400, confidence=0.5),
        _passage("end", "所以先规划逻辑，再生成时间线。", 3600),
    ]

    plan = build_deterministic_narrative_plan(
        passages,
        requirement="解释怎样避免混剪混乱",
        target_duration_ms=3500,
    )

    assert [slot.role for slot in plan.slots] == [
        NarrativeRole.HOOK,
        NarrativeRole.POINT,
        NarrativeRole.CONCLUSION,
    ]
    assert [slot.passage_id for slot in plan.slots] == ["hook", "point", "end"]
    assert plan.actual_duration_ms == 3000
    assert plan.deduplication_groups[0].duplicate_passage_ids == ("repeat",)


def test_deterministic_plan_reports_missing_structure() -> None:
    """验证素材不足时计划明确给出缺失环节和补拍建议。"""
    plan = build_deterministic_narrative_plan(
        [_passage("only", "这是唯一一句。", 0)],
        requirement="制作完整解释视频",
        target_duration_ms=5000,
    )

    assert plan.missing_roles == (NarrativeRole.POINT, NarrativeRole.CONCLUSION)
    assert plan.reshoot_suggestions
    assert "素材不足" in plan.limitations[0]


def test_deterministic_alternative_prefers_unused_passages() -> None:
    """验证规则备选方案在候选充足时优先避开上一版片段。"""
    passages = [
        _passage("old-1", "上一版开场。", 0),
        _passage("old-2", "上一版观点。", 1000),
        _passage("new-1", "新版开场。", 2000, material_id="material-2"),
        _passage("new-2", "新版观点。", 3000, material_id="material-2"),
    ]

    plan = build_deterministic_narrative_plan(
        passages,
        requirement="生成不同版本",
        target_duration_ms=2000,
        previous_passage_ids=["old-1", "old-2"],
    )

    assert [slot.passage_id for slot in plan.slots] == ["new-1", "new-2"]
