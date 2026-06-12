from __future__ import annotations

from video_agent.styles import (
    StyleDimension,
    StyleProfileVersion,
    StyleRule,
    StyleRuleStatus,
    apply_style_profile,
)


def _profile(*rules: StyleRule) -> StyleProfileVersion:
    """创建测试用风格画像。

    参数:
        rules: 画像包含的风格规则。

    返回:
        测试用不可变风格画像。
    """
    return StyleProfileVersion(
        id="version",
        profile_id="profile",
        project_id="project",
        content_type="vlog",
        version=1,
        rules=rules,
        evidence=(),
        source_video_ids=(),
        created_reason="test",
    )


def _rule(
    dimension: StyleDimension,
    value: dict,
    *,
    status: StyleRuleStatus = StyleRuleStatus.ACTIVE,
    user_overridden: bool = False,
) -> StyleRule:
    """创建测试用风格规则。

    参数:
        dimension: 风格维度。
        value: 规则值。
        status: 规则可信状态。
        user_overridden: 是否由用户覆盖。

    返回:
        测试用风格规则。
    """
    return StyleRule(
        id=dimension.value,
        dimension=dimension,
        status=status,
        value=value,
        confidence=1,
        user_overridden=user_overridden,
    )


def test_active_rules_create_constrained_application_plan() -> None:
    """验证可信规则生成画幅、时长和前三秒节奏规划。"""
    profile = _profile(
        _rule(StyleDimension.ASPECT_RATIO, {"value": "9:16"}),
        _rule(StyleDimension.TARGET_DURATION, {"median": 60_000, "iqr": 2_000}),
        _rule(
            StyleDimension.SHOT_RHYTHM,
            {
                "median_shot_duration_ms": {"median": 2_500, "iqr": 300},
                "shot_duration_iqr_ms": {"median": 400, "iqr": 100},
            },
        ),
        _rule(StyleDimension.OPENING_RHYTHM, {"median": 2, "iqr": 0}),
    )

    plan = apply_style_profile(
        profile,
        1920,
        1080,
        5_000,
        candidate_clip_count=10,
        candidate_total_duration_ms=30_000,
    )

    assert (plan.canvas_width, plan.canvas_height) == (1080, 1920)
    assert plan.target_duration_ms == 25_000
    assert plan.regular_clip_duration_ms == 2_500
    assert plan.opening_clip_duration_ms == 1_000
    assert len(plan.applied_rules) == 4


def test_tentative_rule_is_skipped_with_reason() -> None:
    """验证暂定规则不会改变默认值且记录跳过原因。"""
    plan = apply_style_profile(
        _profile(
            _rule(
                StyleDimension.TYPICAL_SHOT_DURATION,
                {"median": 1_000, "iqr": 0},
                status=StyleRuleStatus.TENTATIVE,
            )
        ),
        1920,
        1080,
        5_000,
    )

    assert plan.regular_clip_duration_ms == 5_000
    assert plan.skipped_rules[0].reason == "规则状态为 tentative"


def test_user_override_applies_non_active_rule() -> None:
    """验证用户覆盖的非禁用规则可直接应用。"""
    plan = apply_style_profile(
        _profile(
            _rule(
                StyleDimension.TARGET_DURATION,
                {"median": 30_000, "iqr": 0},
                status=StyleRuleStatus.TENTATIVE,
                user_overridden=True,
            )
        ),
        1920,
        1080,
        5_000,
    )

    assert plan.target_duration_ms == 30_000
    assert plan.applied_rules[0].dimension == StyleDimension.TARGET_DURATION


def test_invalid_rule_value_is_skipped_without_non_positive_duration() -> None:
    """验证非法规则值被跳过且规划不会返回非正时长。"""
    plan = apply_style_profile(
        _profile(
            _rule(StyleDimension.TARGET_DURATION, {"median": -1, "iqr": 0}),
            _rule(StyleDimension.OPENING_RHYTHM, {"median": "many", "iqr": 0}),
        ),
        1920,
        1080,
        5_000,
    )

    assert plan.target_duration_ms is None
    assert plan.regular_clip_duration_ms > 0
    assert plan.opening_clip_duration_ms > 0
    assert {item.reason for item in plan.skipped_rules} == {"规则值结构或数值不合法"}
