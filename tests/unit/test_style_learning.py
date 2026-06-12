from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_agent.styles import (
    FinishedVideoMetrics,
    StyleDimension,
    StyleEvidence,
    StyleProfileVersion,
    StyleRule,
    StyleRuleStatus,
    learn_style_profile,
    revise_style_profile,
)


def _metric(
    video_id: str,
    *,
    content_type: str = "vlog",
    duration_ms: int = 60_000,
    shot_ms: int = 3_000,
    shot_iqr_ms: int = 500,
    opening_cuts: int = 2,
) -> FinishedVideoMetrics:
    """创建测试用标准化历史成片指标。

    参数:
        video_id: 历史成片 ID。
        content_type: 内容类型。
        duration_ms: 成片时长。
        shot_ms: 典型镜头时长。
        shot_iqr_ms: 镜头时长四分位距。
        opening_cuts: 前三秒切换次数。

    返回:
        测试用历史成片指标。
    """
    return FinishedVideoMetrics(
        video_id=video_id,
        content_type=content_type,
        aspect_ratio="9:16",
        duration_ms=duration_ms,
        median_shot_duration_ms=shot_ms,
        shot_duration_iqr_ms=shot_iqr_ms,
        opening_3s_cut_count=opening_cuts,
    )


def _rule(profile: StyleProfileVersion, dimension: StyleDimension) -> StyleRule:
    """从画像中取得指定规则。

    参数:
        profile: 包含规则集合的画像对象。
        dimension: 目标风格维度。

    返回:
        匹配的风格规则。
    """
    return next(rule for rule in profile.rules if rule.dimension == dimension)


def test_single_video_is_observation_and_unsupported_dimensions_unavailable() -> None:
    """验证单条成片不会形成稳定风格，未识别维度明确不可用。"""
    profile = learn_style_profile("project", "vlog", [_metric("one")])

    assert (
        _rule(profile, StyleDimension.TARGET_DURATION).status
        == StyleRuleStatus.OBSERVATION
    )
    assert _rule(profile, StyleDimension.SUBTITLE).status == StyleRuleStatus.UNAVAILABLE
    assert _rule(profile, StyleDimension.SUBTITLE).limitations


def test_three_consistent_videos_create_active_rules() -> None:
    """验证三条一致成片产生可应用规则并保留逐成片证据。"""
    profile = learn_style_profile(
        "project", "vlog", [_metric(str(index)) for index in range(3)]
    )
    rule = _rule(profile, StyleDimension.TYPICAL_SHOT_DURATION)

    assert rule.status == StyleRuleStatus.ACTIVE
    assert rule.confidence == 1
    assert len(rule.evidence_ids) == 3


def test_two_videos_remain_tentative_and_all_trusted_dimensions_are_learned() -> None:
    """验证两条成片最多形成暂定规则，且学习全部首版可信维度。"""
    profile = learn_style_profile("project", "vlog", [_metric("one"), _metric("two")])
    learned = {
        rule.dimension
        for rule in profile.rules
        if rule.status != StyleRuleStatus.UNAVAILABLE
    }

    assert all(
        rule.status == StyleRuleStatus.TENTATIVE
        for rule in profile.rules
        if rule.dimension in learned
    )
    assert learned == {
        StyleDimension.ASPECT_RATIO,
        StyleDimension.TARGET_DURATION,
        StyleDimension.TYPICAL_SHOT_DURATION,
        StyleDimension.SHOT_RHYTHM,
        StyleDimension.OPENING_RHYTHM,
    }


def test_shot_rhythm_consumes_median_and_iqr() -> None:
    """验证镜头节奏规则联合消费典型镜头长度和长度分布 IQR。"""
    profile = learn_style_profile(
        "project",
        "vlog",
        [_metric(str(index), shot_ms=3_000, shot_iqr_ms=500) for index in range(3)],
    )
    rule = _rule(profile, StyleDimension.SHOT_RHYTHM)
    evidence = next(
        item for item in profile.evidence if item.id == rule.evidence_ids[0]
    )

    assert rule.status == StyleRuleStatus.ACTIVE
    assert rule.value["median_shot_duration_ms"]["median"] == 3_000
    assert rule.value["shot_duration_iqr_ms"]["median"] == 500
    assert evidence.observed_value == {
        "median_shot_duration_ms": 3_000,
        "shot_duration_iqr_ms": 500,
    }


def test_numeric_learning_is_robust_to_outlier() -> None:
    """验证异常值不会显著改变数值规则的中位数。"""
    videos = [
        _metric(str(index), duration_ms=value)
        for index, value in enumerate([60_000, 60_000, 61_000, 600_000])
    ]
    profile = learn_style_profile("project", "vlog", videos)
    rule = _rule(profile, StyleDimension.TARGET_DURATION)

    assert rule.value["median"] == 60_500
    assert rule.status == StyleRuleStatus.ACTIVE
    assert rule.confidence == 0.75


def test_learning_isolates_content_type_and_deduplicates_video_votes() -> None:
    """验证学习只使用目标内容类型并按不同成片计票。"""
    profile = learn_style_profile(
        "project",
        "vlog",
        [
            _metric("same"),
            _metric("same", duration_ms=999_000),
            _metric("talk", content_type="talk"),
        ],
    )

    assert profile.source_video_ids == ("same",)
    assert (
        _rule(profile, StyleDimension.TARGET_DURATION).status
        == StyleRuleStatus.OBSERVATION
    )


def test_revision_creates_new_immutable_version() -> None:
    """验证用户修订产生新版本且不覆盖旧画像。"""
    original = learn_style_profile(
        "project", "vlog", [_metric(str(index)) for index in range(3)]
    )
    revised = revise_style_profile(
        original, StyleDimension.TARGET_DURATION, value={"median": 30_000}
    )

    assert original.version == 1
    assert _rule(original, StyleDimension.TARGET_DURATION).value["median"] == 60_000
    assert revised.version == 2
    assert revised.id != original.id
    assert {rule.id for rule in revised.rules}.isdisjoint(
        rule.id for rule in original.rules
    )
    assert _rule(revised, StyleDimension.TARGET_DURATION).value["median"] == 30_000
    assert _rule(revised, StyleDimension.TARGET_DURATION).user_overridden

    disabled = revise_style_profile(revised, StyleDimension.MUSIC, disabled=True)
    assert _rule(disabled, StyleDimension.MUSIC).status == StyleRuleStatus.DISABLED


def test_ids_are_stable_and_globally_namespaced() -> None:
    """验证项目、内容类型和画像 ID 均参与稳定领域 ID。"""
    metrics = [_metric("same"), _metric("talk", content_type="talk")]
    profiles = [
        learn_style_profile("project-a", "vlog", metrics, "profile"),
        learn_style_profile("project-b", "vlog", metrics, "profile"),
        learn_style_profile("project-a", "talk", metrics, "profile"),
        learn_style_profile("project-a", "vlog", metrics, "other-profile"),
    ]
    repeated = learn_style_profile("project-a", "vlog", metrics, "profile")

    assert len({profile.id for profile in profiles}) == len(profiles)
    assert len({rule.id for profile in profiles for rule in profile.rules}) == sum(
        len(profile.rules) for profile in profiles
    )
    assert len(
        {evidence.id for profile in profiles for evidence in profile.evidence}
    ) == sum(len(profile.evidence) for profile in profiles)
    assert repeated.id == profiles[0].id
    assert repeated.rules == profiles[0].rules
    assert repeated.evidence == profiles[0].evidence


def test_style_models_reject_extra_fields() -> None:
    """验证风格领域模型拒绝未知字段。"""
    profile = learn_style_profile("project", "vlog", [_metric("one")])
    with pytest.raises(ValidationError, match="extra"):
        FinishedVideoMetrics.model_validate(
            {**_metric("one").model_dump(), "unknown": True}
        )
    with pytest.raises(ValidationError, match="extra"):
        StyleEvidence.model_validate(
            {
                "id": "e",
                "finished_video_id": "v",
                "content_type": "vlog",
                "dimension": "aspect_ratio",
                "observed_value": {"value": "9:16"},
                "source": "deterministic",
                "confidence": 1,
                "unknown": True,
            }
        )
    with pytest.raises(ValidationError, match="extra"):
        StyleRule.model_validate({**profile.rules[0].model_dump(), "unknown": True})
    with pytest.raises(ValidationError, match="extra"):
        StyleProfileVersion.model_validate({**profile.model_dump(), "unknown": True})
