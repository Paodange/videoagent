from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Any, Iterable

from .models import (
    EvidenceSource,
    FinishedVideoMetrics,
    StyleDimension,
    StyleEvidence,
    StyleProfileVersion,
    StyleRule,
    StyleRuleStatus,
)

_UNAVAILABLE = {
    StyleDimension.SUBTITLE: "尚未分析字幕字体、动画和位置",
    StyleDimension.MUSIC: "尚未分析配乐类型、音量和踩点",
    StyleDimension.TRANSITION: "尚未分析转场类型",
    StyleDimension.COLOR: "尚未分析调色参数和滤镜",
}


def _stable_id(kind: str, *parts: str | int | StyleDimension) -> str:
    """生成无分隔符歧义的稳定领域 ID。

    参数:
        kind: 领域对象类型。
        parts: 按领域唯一键排列的组成部分。

    返回:
        包含长度前缀的确定性 ID。
    """
    return ":".join((kind, *(f"{len(str(part))}:{part}" for part in parts)))


def _quartiles(values: list[int]) -> tuple[float, float]:
    """计算适合小样本的上下四分位数。

    参数:
        values: 待计算的非空整数样本。

    返回:
        上下四分位数。
    """
    ordered = sorted(values)
    middle = len(ordered) // 2
    lower = ordered[:middle] or ordered
    upper = ordered[-middle:] or ordered
    return float(median(lower)), float(median(upper))


def _status(sample_count: int, support_ratio: float) -> StyleRuleStatus:
    """根据样本量和支持比例确定规则可信状态。

    参数:
        sample_count: 不同历史成片数量。
        support_ratio: 支持该规则的成片比例。

    返回:
        对应的可信状态。
    """
    if sample_count == 1:
        return StyleRuleStatus.OBSERVATION
    if sample_count >= 3 and support_ratio >= 0.6:
        return StyleRuleStatus.ACTIVE
    return StyleRuleStatus.TENTATIVE


def _evidence(
    videos: list[FinishedVideoMetrics],
    dimension: StyleDimension,
    field: str,
    namespace: tuple[str, str, str],
) -> tuple[StyleEvidence, ...]:
    """为指定维度生成逐成片证据。

    参数:
        videos: 同一内容类型的去重历史成片。
        dimension: 待生成证据的风格维度。
        field: 指标模型中的来源字段名。
        namespace: 项目、内容类型和画像 ID 组成的命名空间。

    返回:
        按成片 ID 排序的证据元组。
    """
    return tuple(
        StyleEvidence(
            id=_stable_id("evidence", *namespace, video.video_id, dimension),
            finished_video_id=video.video_id,
            content_type=video.content_type,
            dimension=dimension,
            observed_value={"value": getattr(video, field)},
            source=EvidenceSource.DETERMINISTIC,
            confidence=1,
        )
        for video in videos
    )


def _numeric_rule(
    videos: list[FinishedVideoMetrics],
    dimension: StyleDimension,
    field: str,
    namespace: tuple[str, str, str],
) -> tuple[StyleRule, tuple[StyleEvidence, ...]]:
    """使用中位数和四分位距学习稳健数值规则。

    参数:
        videos: 同一内容类型的去重历史成片。
        dimension: 待学习的数值维度。
        field: 指标模型中的来源字段名。
        namespace: 项目、内容类型和画像 ID 组成的命名空间。

    返回:
        学习得到的规则及逐成片证据。
    """
    evidences = _evidence(videos, dimension, field, namespace)
    values = [int(getattr(video, field)) for video in videos]
    center = float(median(values))
    q1, q3 = _quartiles(values)
    iqr = q3 - q1
    # 兼顾零离散样本和轻微测量波动，同时让明显异常值不支配画像。
    tolerance = max(iqr * 1.5, abs(center) * 0.2, 1)
    supporting = tuple(
        evidence.id
        for evidence, value in zip(evidences, values, strict=True)
        if abs(value - center) <= tolerance
    )
    ratio = len(supporting) / len(videos)
    rule = StyleRule(
        id=_stable_id("rule", *namespace, 1, dimension),
        dimension=dimension,
        status=_status(len(videos), ratio),
        value={"median": center, "iqr": iqr},
        confidence=ratio,
        evidence_ids=supporting,
        limitations=("小样本统计仅代表已分析的同类成片",),
    )
    return rule, evidences


def _categorical_rule(
    videos: list[FinishedVideoMetrics],
    dimension: StyleDimension,
    field: str,
    namespace: tuple[str, str, str],
) -> tuple[StyleRule, tuple[StyleEvidence, ...]]:
    """按不同成片计票学习分类规则。

    参数:
        videos: 同一内容类型的去重历史成片。
        dimension: 待学习的分类维度。
        field: 指标模型中的来源字段名。
        namespace: 项目、内容类型和画像 ID 组成的命名空间。

    返回:
        学习得到的规则及逐成片证据。
    """
    evidences = _evidence(videos, dimension, field, namespace)
    values = [str(getattr(video, field)) for video in videos]
    winner, count = Counter(values).most_common(1)[0]
    supporting = tuple(
        e.id for e, value in zip(evidences, values, strict=True) if value == winner
    )
    ratio = count / len(videos)
    return (
        StyleRule(
            id=_stable_id("rule", *namespace, 1, dimension),
            dimension=dimension,
            status=_status(len(videos), ratio),
            value={"value": winner},
            confidence=ratio,
            evidence_ids=supporting,
            limitations=("分类偏好仅代表已分析的同类成片",),
        ),
        evidences,
    )


def _shot_rhythm_rule(
    videos: list[FinishedVideoMetrics],
    namespace: tuple[str, str, str],
) -> tuple[StyleRule, tuple[StyleEvidence, ...]]:
    """联合镜头时长中位数和 IQR 学习镜头长度分布节奏。

    参数:
        videos: 同一内容类型的去重历史成片。
        namespace: 项目、内容类型和画像 ID 组成的命名空间。

    返回:
        镜头节奏规则及逐成片联合证据。
    """
    dimension = StyleDimension.SHOT_RHYTHM
    medians = [video.median_shot_duration_ms for video in videos]
    iqrs = [video.shot_duration_iqr_ms for video in videos]
    median_center = float(median(medians))
    iqr_center = float(median(iqrs))
    median_q1, median_q3 = _quartiles(medians)
    iqr_q1, iqr_q3 = _quartiles(iqrs)
    median_spread = median_q3 - median_q1
    iqr_spread = iqr_q3 - iqr_q1
    # 联合支持要求典型镜头长度和离散程度都接近群体中心。
    supporting_indexes = {
        index
        for index, (shot_median, shot_iqr) in enumerate(zip(medians, iqrs, strict=True))
        if abs(shot_median - median_center)
        <= max(median_spread * 1.5, median_center * 0.2, 1)
        and abs(shot_iqr - iqr_center) <= max(iqr_spread * 1.5, iqr_center * 0.2, 1)
    }
    evidences = tuple(
        StyleEvidence(
            id=_stable_id("evidence", *namespace, video.video_id, dimension),
            finished_video_id=video.video_id,
            content_type=video.content_type,
            dimension=dimension,
            observed_value={
                "median_shot_duration_ms": video.median_shot_duration_ms,
                "shot_duration_iqr_ms": video.shot_duration_iqr_ms,
            },
            source=EvidenceSource.DETERMINISTIC,
            confidence=1,
        )
        for video in videos
    )
    ratio = len(supporting_indexes) / len(videos)
    return (
        StyleRule(
            id=_stable_id("rule", *namespace, 1, dimension),
            dimension=dimension,
            status=_status(len(videos), ratio),
            value={
                "median_shot_duration_ms": {
                    "median": median_center,
                    "iqr": median_spread,
                },
                "shot_duration_iqr_ms": {"median": iqr_center, "iqr": iqr_spread},
            },
            confidence=ratio,
            evidence_ids=tuple(
                evidence.id
                for index, evidence in enumerate(evidences)
                if index in supporting_indexes
            ),
            limitations=("小样本统计仅代表已分析的同类成片",),
        ),
        evidences,
    )


def learn_style_profile(
    project_id: str,
    content_type: str,
    metrics: Iterable[FinishedVideoMetrics],
    profile_id: str = "default",
    version: int = 1,
) -> StyleProfileVersion:
    """从标准化历史成片指标学习首版风格画像。

    参数:
        project_id: 所属项目 ID。
        content_type: 本次学习的内容类型，其他类型会被隔离。
        metrics: 可迭代的标准化历史成片指标。
        profile_id: 稳定画像 ID。
        version: 待创建的正整数画像版本号。

    返回:
        新建的首个不可变画像版本。

    异常:
        ValueError: 没有目标内容类型的历史成片，或版本号无效时抛出。
    """
    if version <= 0:
        raise ValueError("画像版本号必须大于零")
    # 按成片 ID 去重，防止重复记录放大单条成片的投票权。
    selected = sorted(
        {
            item.video_id: item for item in metrics if item.content_type == content_type
        }.values(),
        key=lambda item: item.video_id,
    )
    if not selected:
        raise ValueError("没有目标内容类型的历史成片指标")

    namespace = (project_id, content_type, profile_id)
    learned: list[tuple[StyleRule, tuple[StyleEvidence, ...]]] = [
        _categorical_rule(
            selected, StyleDimension.ASPECT_RATIO, "aspect_ratio", namespace
        ),
        _numeric_rule(
            selected, StyleDimension.TARGET_DURATION, "duration_ms", namespace
        ),
        _numeric_rule(
            selected,
            StyleDimension.TYPICAL_SHOT_DURATION,
            "median_shot_duration_ms",
            namespace,
        ),
        _shot_rhythm_rule(selected, namespace),
        _numeric_rule(
            selected, StyleDimension.OPENING_RHYTHM, "opening_3s_cut_count", namespace
        ),
    ]
    rules = [item[0] for item in learned]
    evidences = [evidence for item in learned for evidence in item[1]]
    if version != 1:
        # 学习算法保持稳定，仅为新不可变版本重新命名规则与证据。
        evidence_ids = {
            evidence.id: _stable_id(
                "evidence",
                *namespace,
                version,
                evidence.finished_video_id,
                evidence.dimension,
            )
            for evidence in evidences
        }
        evidences = [
            StyleEvidence.model_validate(
                {**item.model_dump(), "id": evidence_ids[item.id]}
            )
            for item in evidences
        ]
        rules = [
            StyleRule.model_validate(
                {
                    **rule.model_dump(),
                    "id": _stable_id("rule", *namespace, version, rule.dimension),
                    "evidence_ids": tuple(
                        evidence_ids[item] for item in rule.evidence_ids
                    ),
                }
            )
            for rule in rules
        ]
    rules.extend(
        StyleRule(
            id=_stable_id("rule", *namespace, version, dimension),
            dimension=dimension,
            status=StyleRuleStatus.UNAVAILABLE,
            value={},
            confidence=0,
            limitations=(limitation,),
        )
        for dimension, limitation in _UNAVAILABLE.items()
    )
    return StyleProfileVersion(
        id=_stable_id("profile-version", *namespace, version),
        profile_id=profile_id,
        project_id=project_id,
        content_type=content_type,
        version=version,
        rules=tuple(rules),
        evidence=tuple(evidences),
        source_video_ids=tuple(video.video_id for video in selected),
        created_reason="learned",
    )


def revise_style_profile(
    profile: StyleProfileVersion,
    dimension: StyleDimension,
    *,
    value: dict[str, Any] | None = None,
    disabled: bool = False,
) -> StyleProfileVersion:
    """通过复制创建画像修订版本。

    参数:
        profile: 待修订的不可变画像版本。
        dimension: 待修订的风格维度。
        value: 用户指定的新规则值；不修改值时可省略。
        disabled: 是否禁用该规则。

    返回:
        版本号递增的新画像，原画像保持不变。

    异常:
        ValueError: 指定维度不存在，或同时未提供修改值且未禁用时抛出。
    """
    if value is None and not disabled:
        raise ValueError("修订必须提供新值或禁用规则")
    if not any(rule.dimension == dimension for rule in profile.rules):
        raise ValueError("画像中不存在指定风格维度")

    rules = tuple(
        StyleRule.model_validate(
            {
                **rule.model_dump(),
                "id": _stable_id(
                    "rule",
                    profile.project_id,
                    profile.content_type,
                    profile.profile_id,
                    profile.version + 1,
                    rule.dimension,
                ),
                **(
                    {
                        "status": StyleRuleStatus.DISABLED
                        if disabled
                        else StyleRuleStatus.ACTIVE,
                        "value": rule.value if value is None else value,
                        "confidence": 1.0,
                        "user_overridden": True,
                        "limitations": rule.limitations + ("规则已由用户修订",),
                    }
                    if rule.dimension == dimension
                    else {}
                ),
            }
        )
        for rule in profile.rules
    )
    version = profile.version + 1
    return StyleProfileVersion.model_validate(
        {
            **profile.model_dump(),
            "id": _stable_id(
                "profile-version",
                profile.project_id,
                profile.content_type,
                profile.profile_id,
                version,
            ),
            "version": version,
            "rules": rules,
            "created_reason": "user_revision",
        }
    )
