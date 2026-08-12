from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from video_agent.editing.speech import SpeechPassage


class NarrativeRole(StrEnum):
    """定义普通话口播片段在成片中的叙事职责。"""

    HOOK = "hook"
    BACKGROUND = "background"
    POINT = "point"
    EXPLANATION = "explanation"
    EXAMPLE = "example"
    CONCLUSION = "conclusion"
    CALL_TO_ACTION = "call_to_action"


class DeduplicationGroup(BaseModel):
    """记录确定性去重中保留候选与被淘汰候选的关系。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kept_passage_id: str = Field(min_length=1)
    duplicate_passage_ids: tuple[str, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)


class DeduplicationResult(BaseModel):
    """汇总确定性去重后的候选和证据。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    passages: tuple[SpeechPassage, ...]
    groups: tuple[DeduplicationGroup, ...]


class NarrativeSlot(BaseModel):
    """描述最终成片中由可信候选承担的叙事槽位。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: NarrativeRole
    passage_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class LogicalEditPlan(BaseModel):
    """记录可解释、可校验的普通话口播逻辑剪辑计划。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    requirement: str = Field(min_length=1)
    target_duration_ms: int = Field(gt=0)
    actual_duration_ms: int = Field(ge=0)
    slots: tuple[NarrativeSlot, ...]
    deduplication_groups: tuple[DeduplicationGroup, ...] = ()
    missing_roles: tuple[NarrativeRole, ...] = ()
    reshoot_suggestions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


def _deduplication_key(text: str) -> str:
    """生成不受空白和常见标点影响的确定性去重键。

    参数:
        text: 候选原始台词。

    返回:
        仅保留文字、字母和数字并转为小写的去重键。
    """
    return "".join(re.findall(r"[\w\u4e00-\u9fff]", text.lower(), flags=re.UNICODE))


def _quality_key(passage: SpeechPassage, index: int) -> tuple[float, int, int]:
    """生成重复候选的稳定质量比较键。

    参数:
        passage: 待评价的完整句候选。
        index: 候选原始输入顺序。

    返回:
        依次按置信度、上下文独立性和原始顺序比较的元组。
    """
    return (
        passage.confidence if passage.confidence is not None else 0.5,
        int(not passage.leading_context_dependency),
        -index,
    )


def deduplicate_passages(passages: list[SpeechPassage]) -> DeduplicationResult:
    """删除文本完全相同或规范化后相同的候选并保留证据。

    参数:
        passages: 待去重的完整句候选。

    返回:
        保留候选、重复组和确定性选择理由。
    """
    indexed_groups: dict[str, list[tuple[int, SpeechPassage]]] = {}
    for index, passage in enumerate(passages):
        indexed_groups.setdefault(_deduplication_key(passage.text), []).append((index, passage))

    kept: list[tuple[int, SpeechPassage]] = []
    groups: list[DeduplicationGroup] = []
    for items in indexed_groups.values():
        kept_index, kept_passage = max(items, key=lambda item: _quality_key(item[1], item[0]))
        kept.append((kept_index, kept_passage))
        duplicates = tuple(item.id for _, item in items if item.id != kept_passage.id)
        if duplicates:
            groups.append(
                DeduplicationGroup(
                    kept_passage_id=kept_passage.id,
                    duplicate_passage_ids=duplicates,
                    reason="规范化台词完全相同，保留综合质量更高的候选",
                )
            )
    kept.sort(key=lambda item: item[0])
    return DeduplicationResult(
        passages=tuple(item for _, item in kept),
        groups=tuple(groups),
    )


def validate_passage_sequence(passages: list[SpeechPassage]) -> None:
    """校验候选序列不存在悬空开头或完整句复用。

    参数:
        passages: 按成片顺序排列的完整句候选。

    异常:
        ValueError: 首段依赖上文或多个候选重复使用同一句时抛出。
    """
    if passages and passages[0].leading_context_dependency:
        raise ValueError("成片第一个候选依赖上文，不能形成独立开场")
    used_sentence_ids: set[str] = set()
    for passage in passages:
        repeated = used_sentence_ids.intersection(passage.sentence_ids)
        if repeated:
            raise ValueError(f"候选重复使用完整句: {', '.join(sorted(repeated))}")
        used_sentence_ids.update(passage.sentence_ids)


def _default_roles(count: int) -> tuple[NarrativeRole, ...]:
    """根据可用候选数量生成首版默认口播结构。

    参数:
        count: 最终可容纳的候选数量。

    返回:
        从开场到结尾的叙事职责序列。
    """
    if count <= 0:
        return ()
    if count == 1:
        return (NarrativeRole.HOOK,)
    if count == 2:
        return (NarrativeRole.HOOK, NarrativeRole.CONCLUSION)
    middle = [NarrativeRole.POINT]
    middle.extend(NarrativeRole.EXPLANATION for _ in range(count - 3))
    return (NarrativeRole.HOOK, *middle, NarrativeRole.CONCLUSION)


def build_deterministic_narrative_plan(
    passages: list[SpeechPassage],
    requirement: str,
    target_duration_ms: int,
) -> LogicalEditPlan:
    """在模型不可用时构建完整句、去重且可解释的保守叙事计划。

    参数:
        passages: 已按可信来源顺序排列的完整句候选。
        requirement: 用户的自然语言成片需求。
        target_duration_ms: 目标成片时长，单位毫秒。

    返回:
        使用默认口播结构的确定性逻辑剪辑计划。

    异常:
        ValueError: 需求、目标时长或候选序列不合法时抛出。
    """
    normalized_requirement = requirement.strip()
    if not normalized_requirement:
        raise ValueError("requirement 不能为空")
    if target_duration_ms <= 0:
        raise ValueError("target_duration_ms 必须大于零")
    deduplicated = deduplicate_passages(passages)
    selected: list[SpeechPassage] = []
    used_sentence_ids: set[str] = set()
    duration_ms = 0
    for passage in deduplicated.passages:
        if not selected and passage.leading_context_dependency:
            continue
        if used_sentence_ids.intersection(passage.sentence_ids):
            continue
        if duration_ms + passage.duration_ms > target_duration_ms:
            continue
        selected.append(passage)
        used_sentence_ids.update(passage.sentence_ids)
        duration_ms += passage.duration_ms
    validate_passage_sequence(selected)
    roles = _default_roles(len(selected))
    required_roles = (NarrativeRole.HOOK, NarrativeRole.POINT, NarrativeRole.CONCLUSION)
    missing_roles = tuple(role for role in required_roles if role not in roles)
    limitations = ["未调用叙事模型，按可信候选原顺序生成保守计划"]
    suggestions: list[str] = []
    if missing_roles:
        limitations.insert(0, "素材不足，无法形成完整的开场、核心观点和结尾结构")
        suggestions.append(
            "建议补拍："
            + "、".join(
                {
                    NarrativeRole.HOOK: "一句能独立成立的开场钩子",
                    NarrativeRole.POINT: "明确表达核心观点的完整句",
                    NarrativeRole.CONCLUSION: "总结观点或给出行动建议的结尾",
                }[role]
                for role in missing_roles
            )
        )
    slots = tuple(
        NarrativeSlot(
            role=role,
            passage_id=passage.id,
            reason="确定性降级：保留完整句并按可信来源顺序编排",
        )
        for role, passage in zip(roles, selected, strict=True)
    )
    return LogicalEditPlan(
        requirement=normalized_requirement,
        target_duration_ms=target_duration_ms,
        actual_duration_ms=duration_ms,
        slots=slots,
        deduplication_groups=deduplicated.groups,
        missing_roles=missing_roles,
        reshoot_suggestions=tuple(suggestions),
        limitations=tuple(limitations),
    )
