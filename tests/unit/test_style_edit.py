from __future__ import annotations

from pathlib import Path

import pytest

from video_agent.analysis import stable_segment_id
from video_agent.mcp import server
from video_agent.styles import (
    StyleDimension,
    StyleProfileVersion,
    StyleRule,
    StyleRuleStatus,
)


def _setup_project(
    tmp_path: Path, monkeypatch, name: str, durations: list[int]
) -> tuple[dict, list[dict]]:
    """创建带可信视频素材索引的测试项目。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        name: 项目名称及目录后缀。
        durations: 各视频素材时长，单位为毫秒。

    返回:
        测试项目记录和素材记录列表。
    """
    materials_dir = tmp_path / f"materials-{name}"
    materials_dir.mkdir()
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create(
        name, str(materials_dir), str(tmp_path / f"output-{name}")
    )
    materials = []
    for index, duration in enumerate(durations):
        relative_path = f"{index}.mp4"
        path = materials_dir / relative_path
        path.write_bytes(b"video")
        materials.append(
            {
                "id": server._material_id(project["id"], relative_path),
                "path": str(path),
                "relative_path": relative_path,
                "duration_ms": duration,
                "streams": [{"type": "video", "width": 1920, "height": 1080}],
            }
        )
    server._write("materials", {"id": project["id"], "materials": materials})
    return project, materials


def _write_segments(project_id: str, materials: list[dict]) -> None:
    """为素材写入覆盖完整可用时长的可信片段。

    参数:
        project_id: 片段所属项目 ID。
        materials: 待生成片段的可信素材记录。
    """
    for index, material in enumerate(materials):
        segment = {
            "id": stable_segment_id(material["id"], 0, 0, material["duration_ms"]),
            "project_id": project_id,
            "material_id": material["id"],
            "index": 0,
            "kind": "shot",
            "start_ms": 0,
            "end_ms": material["duration_ms"],
            "keyframe_path": None,
            "transcript": "重点" if index == len(materials) - 1 else None,
            "visual_summary": None,
            "visual_confidence": None,
            "labels": [],
        }
        server._write("material_segments", segment)


def _rule(
    rule_id: str,
    dimension: StyleDimension,
    value: dict,
    *,
    status: StyleRuleStatus = StyleRuleStatus.ACTIVE,
) -> StyleRule:
    """创建测试用风格规则。

    参数:
        rule_id: 规则稳定 ID。
        dimension: 风格维度。
        value: 规则结构化值。
        status: 规则可信状态。

    返回:
        测试用风格规则。
    """
    return StyleRule(
        id=rule_id,
        dimension=dimension,
        status=status,
        value=value,
        confidence=1,
    )


def _persist_profile(
    project_id: str, version: int, *rules: StyleRule
) -> StyleProfileVersion:
    """持久化测试用可信风格画像版本。

    参数:
        project_id: 画像所属项目 ID。
        version: 不可变画像版本号。
        rules: 画像包含的风格规则。

    返回:
        已持久化的可信风格画像版本。
    """
    profile = StyleProfileVersion(
        id=f"{project_id}-style-v{version}",
        profile_id="default",
        project_id=project_id,
        content_type="vlog",
        version=version,
        rules=rules,
        evidence=(),
        source_video_ids=(),
        created_reason="test",
    )
    server._persist_style_profile(profile)
    return profile


def _durations(edit: dict) -> list[int]:
    """读取剪辑主视频轨全部片段时长。

    参数:
        edit: 待读取的剪辑记录。

    返回:
        主视频轨片段时长列表。
    """
    return [clip["duration_ms"] for clip in edit["timeline"]["tracks"][0]["clips"]]


def test_active_style_changes_canvas_durations_and_target(tmp_path: Path, monkeypatch) -> None:
    """验证激活画像改变画布、前三秒节奏、常规节奏和目标时长。"""
    project, materials = _setup_project(tmp_path, monkeypatch, "active", [5000] * 5)
    _write_segments(project["id"], materials)
    profile = _persist_profile(
        project["id"],
        1,
        _rule("aspect", StyleDimension.ASPECT_RATIO, {"value": "9:16"}),
        _rule(
            "regular",
            StyleDimension.TYPICAL_SHOT_DURATION,
            {"median": 2000, "iqr": 0},
        ),
        _rule("opening", StyleDimension.OPENING_RHYTHM, {"median": 2, "iqr": 0}),
        _rule(
            "target",
            StyleDimension.TARGET_DURATION,
            {"median": 4500, "iqr": 0},
        ),
    )

    edit = server.edit_create(project["id"], "重点", style_id="default")

    assert edit["timeline"]["canvas"] == {"width": 1080, "height": 1920, "fps": 30}
    assert _durations(edit) == [1000, 1000, 1000, 1500]
    assert edit["selection_evidence"][0]["material_id"] == materials[-1]["id"]
    assert edit["style_application"]["version_id"] == profile.id
    assert edit["style_application"]["plan"]["target_duration_ms"] == 4500
    assert len(edit["style_application"]["applied_rules"]) == 4


def test_tentative_style_rule_does_not_apply(tmp_path: Path, monkeypatch) -> None:
    """验证暂定规则不改变 edit 默认行为并持久化跳过原因。"""
    project, materials = _setup_project(tmp_path, monkeypatch, "tentative", [7000])
    _persist_profile(
        project["id"],
        1,
        _rule(
            "regular",
            StyleDimension.TYPICAL_SHOT_DURATION,
            {"median": 1000, "iqr": 0},
            status=StyleRuleStatus.TENTATIVE,
        ),
    )

    edit = server.edit_create(project["id"], "", style_id="default")

    assert _durations(edit) == [5000]
    assert edit["style_application"]["applied_rules"] == []
    assert edit["style_application"]["skipped_rules"][0]["reason"] == "规则状态为 tentative"


def test_user_revision_applies_and_old_version_is_reproducible(
    tmp_path: Path, monkeypatch
) -> None:
    """验证用户修订成为当前规则，且指定旧版本仍可复现原时长。"""
    project, materials = _setup_project(tmp_path, monkeypatch, "revision", [5000])
    _persist_profile(
        project["id"],
        1,
        _rule(
            "regular",
            StyleDimension.TYPICAL_SHOT_DURATION,
            {"median": 3000, "iqr": 0},
            status=StyleRuleStatus.TENTATIVE,
        ),
    )
    revised = server.style_revise(
        project["id"], "default", "typical_shot_duration", {"median": 1200, "iqr": 0}
    )

    current = server.edit_create(project["id"], "", style_id="default")
    old = server.edit_create(project["id"], "", style_id="default", style_version=1)

    assert _durations(current) == [1200]
    assert current["style_application"]["version_id"] == revised["id"]
    assert _durations(old) == [5000]
    assert old["style_application"]["version"] == 1


def test_style_rejects_cross_project_and_version_without_id(
    tmp_path: Path, monkeypatch
) -> None:
    """验证 edit 拒绝跨项目画像及未指定画像 ID 的版本号。"""
    first, _ = _setup_project(tmp_path, monkeypatch, "first", [5000])
    second, _ = _setup_project(tmp_path, monkeypatch, "second", [5000])
    _persist_profile(first["id"], 1)

    with pytest.raises(ValueError):
        server.edit_create(second["id"], "", style_id="default")
    with pytest.raises(ValueError, match="只能与 style_id"):
        server.edit_create(second["id"], "", style_version=1)


def test_style_durations_never_exceed_trusted_candidate_bounds(
    tmp_path: Path, monkeypatch
) -> None:
    """验证样式时长不会越过可信片段可用边界，候选不足时诚实缩短。"""
    project, materials = _setup_project(tmp_path, monkeypatch, "bounds", [400, 1200])
    _write_segments(project["id"], materials)
    _persist_profile(
        project["id"],
        1,
        _rule(
            "regular",
            StyleDimension.TYPICAL_SHOT_DURATION,
            {"median": 2000, "iqr": 0},
        ),
        _rule(
            "target",
            StyleDimension.TARGET_DURATION,
            {"median": 10_000, "iqr": 0},
        ),
    )

    edit = server.edit_create(project["id"], "", style_id="default")

    assert sorted(_durations(edit)) == [400, 1200]
    assert sum(_durations(edit)) == 1600
    assert edit["style_application"]["plan"]["target_duration_ms"] == 1600


def test_edit_without_style_keeps_existing_behavior(tmp_path: Path, monkeypatch) -> None:
    """验证未指定画像时保持默认画布、片段时长和空样式应用记录。"""
    project, _ = _setup_project(tmp_path, monkeypatch, "plain", [7000])

    edit = server.edit_create(project["id"], "", max_clip_duration_ms=3000)

    assert edit["timeline"]["canvas"] == {"width": 1920, "height": 1080, "fps": 30}
    assert _durations(edit) == [3000]
    assert edit["style_application"] is None
