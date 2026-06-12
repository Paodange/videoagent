from __future__ import annotations

from math import isfinite
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .models import StyleDimension, StyleProfileVersion, StyleRule, StyleRuleStatus


class AppliedStyleRule(BaseModel):
    """记录成功应用到规划结果的风格规则。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    dimension: StyleDimension


class SkippedStyleRule(BaseModel):
    """记录未应用的风格规则及原因。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    dimension: StyleDimension
    reason: str = Field(min_length=1)


class StyleApplicationPlan(BaseModel):
    """描述风格规则纯应用后得到的剪辑规划参数。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    canvas_width: int = Field(gt=0)
    canvas_height: int = Field(gt=0)
    target_duration_ms: int | None = Field(default=None, gt=0)
    regular_clip_duration_ms: int = Field(gt=0)
    opening_clip_duration_ms: int = Field(gt=0)
    applied_rules: tuple[AppliedStyleRule, ...]
    skipped_rules: tuple[SkippedStyleRule, ...]


def _number(value: Any, *, allow_zero: bool = False) -> float | None:
    """读取有限的业务数值。

    参数:
        value: 待读取的任意值。
        allow_zero: 是否允许数值为零。

    返回:
        合法有限数值；值不合法时返回空。
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    if not isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        return None
    return number


def _numeric_median(value: Any, *, allow_zero: bool = False) -> int | None:
    """严格读取中位数规则值。

    参数:
        value: 规则值字典。
        allow_zero: 是否允许中位数为零。

    返回:
        四舍五入后的合法中位数；结构或数值不合法时返回空。
    """
    if not isinstance(value, dict) or set(value) != {"median", "iqr"}:
        return None
    median = _number(value["median"], allow_zero=allow_zero)
    iqr = _number(value["iqr"], allow_zero=True)
    if median is None or iqr is None:
        return None
    result = round(median)
    return result if result > 0 or (allow_zero and result == 0) else None


def _rule_value(rule: StyleRule) -> int | tuple[int, int] | None:
    """解析并严格校验可应用风格规则值。

    参数:
        rule: 待解析的风格规则。

    返回:
        规则对应的整数或画布尺寸；规则不支持或值不合法时返回空。
    """
    if rule.dimension == StyleDimension.ASPECT_RATIO:
        if set(rule.value) != {"value"} or not isinstance(rule.value["value"], str):
            return None
        return {"9:16": (1080, 1920), "16:9": (1920, 1080)}.get(rule.value["value"])
    if rule.dimension in {
        StyleDimension.TARGET_DURATION,
        StyleDimension.TYPICAL_SHOT_DURATION,
        StyleDimension.OPENING_RHYTHM,
    }:
        return _numeric_median(
            rule.value, allow_zero=rule.dimension == StyleDimension.OPENING_RHYTHM
        )
    if rule.dimension == StyleDimension.SHOT_RHYTHM:
        if set(rule.value) != {
            "median_shot_duration_ms",
            "shot_duration_iqr_ms",
        }:
            return None
        median = _numeric_median(rule.value["median_shot_duration_ms"])
        iqr = _numeric_median(rule.value["shot_duration_iqr_ms"], allow_zero=True)
        return median if median is not None and iqr is not None else None
    return None


def apply_style_profile(
    profile: StyleProfileVersion,
    default_canvas_width: int,
    default_canvas_height: int,
    default_max_clip_duration_ms: int,
    *,
    candidate_clip_count: int | None = None,
    candidate_total_duration_ms: int | None = None,
) -> StyleApplicationPlan:
    """将可信风格规则纯应用为剪辑规划参数。

    参数:
        profile: 待应用的不可变风格画像版本。
        default_canvas_width: 无可用画幅规则时采用的默认画布宽度。
        default_canvas_height: 无可用画幅规则时采用的默认画布高度。
        default_max_clip_duration_ms: 无可用节奏规则时采用的默认最大片段时长。
        candidate_clip_count: 可选候选片段数量，用于限制可实现目标时长；可为零。
        candidate_total_duration_ms: 可选候选片段总时长，用于限制可实现目标时长；可为零。

    返回:
        严格校验且不包含非正时长的风格应用规划。

    异常:
        ValueError: 默认参数或候选片段信息不合法时抛出。
    """
    defaults = (
        default_canvas_width,
        default_canvas_height,
        default_max_clip_duration_ms,
    )
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value <= 0
        for value in defaults
    ):
        raise ValueError("默认画布宽高和最大片段时长必须为正整数")
    for name, value in (
        ("candidate_clip_count", candidate_clip_count),
        ("candidate_total_duration_ms", candidate_total_duration_ms),
    ):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 0
        ):
            raise ValueError(f"{name} 必须为非负整数")

    width, height = default_canvas_width, default_canvas_height
    regular = opening = default_max_clip_duration_ms
    target: int | None = None
    applied: list[AppliedStyleRule] = []
    skipped: list[SkippedStyleRule] = []

    for rule in profile.rules:
        if rule.status != StyleRuleStatus.ACTIVE and not rule.user_overridden:
            skipped.append(
                SkippedStyleRule(
                    rule_id=rule.id,
                    dimension=rule.dimension,
                    reason=f"规则状态为 {rule.status.value}",
                )
            )
            continue
        if rule.status == StyleRuleStatus.DISABLED:
            skipped.append(
                SkippedStyleRule(
                    rule_id=rule.id, dimension=rule.dimension, reason="规则已禁用"
                )
            )
            continue
        value = _rule_value(rule)
        if value is None:
            reason = (
                "当前规划器不支持该风格维度"
                if rule.dimension
                not in {
                    StyleDimension.ASPECT_RATIO,
                    StyleDimension.TARGET_DURATION,
                    StyleDimension.TYPICAL_SHOT_DURATION,
                    StyleDimension.SHOT_RHYTHM,
                    StyleDimension.OPENING_RHYTHM,
                }
                else "规则值结构或数值不合法"
            )
            skipped.append(
                SkippedStyleRule(
                    rule_id=rule.id, dimension=rule.dimension, reason=reason
                )
            )
            continue

        if rule.dimension == StyleDimension.ASPECT_RATIO:
            width, height = value  # type: ignore[misc]
        elif rule.dimension == StyleDimension.TARGET_DURATION:
            target = int(value)
        elif rule.dimension in {
            StyleDimension.TYPICAL_SHOT_DURATION,
            StyleDimension.SHOT_RHYTHM,
        }:
            regular = min(int(value), default_max_clip_duration_ms)
        elif rule.dimension == StyleDimension.OPENING_RHYTHM:
            # 前三秒有 cuts 次切换，对应 cuts + 1 个片段。
            opening = min(max(round(3000 / (int(value) + 1)), 1), regular)
        applied.append(AppliedStyleRule(rule_id=rule.id, dimension=rule.dimension))

    limits = [limit for limit in (candidate_total_duration_ms,) if limit is not None]
    if candidate_clip_count is not None:
        limits.append(candidate_clip_count * regular)
    if target is not None and limits:
        target = min(target, *limits)
        if target <= 0:
            target = None
    opening = min(opening, regular)
    return StyleApplicationPlan(
        canvas_width=width,
        canvas_height=height,
        target_duration_ms=target,
        regular_clip_duration_ms=regular,
        opening_clip_duration_ms=opening,
        applied_rules=tuple(applied),
        skipped_rules=tuple(skipped),
    )


plan_style_application = apply_style_profile
