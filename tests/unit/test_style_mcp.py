from __future__ import annotations

from pathlib import Path

import pytest

from video_agent.analysis.finished import stable_finished_video_id
from video_agent.mcp import server
from video_agent.styles import StyleDimension, StyleRuleStatus


def _project(tmp_path: Path, monkeypatch, name: str = "项目") -> dict:
    """创建隔离数据目录下的测试项目。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        name: 项目显示名称。

    返回:
        新建项目记录。
    """
    materials = tmp_path / f"materials-{name}"
    materials.mkdir()
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    return server.project_create(name, str(materials), str(tmp_path / f"output-{name}"))


def _metric(project_id: str, relative_path: str, *, content_type: str = "vlog") -> dict:
    """构造带可信项目绑定的历史成片指标记录。

    参数:
        project_id: 指标所属项目 ID。
        relative_path: 历史成片相对路径。
        content_type: 指标所属内容类型。

    返回:
        可直接持久化的指标记录。
    """
    video_id = stable_finished_video_id(project_id, relative_path)
    return {
        "id": video_id,
        "project_id": project_id,
        "relative_path": relative_path,
        "video_id": video_id,
        "content_type": content_type,
        "aspect_ratio": "9:16",
        "duration_ms": 60_000,
        "median_shot_duration_ms": 3_000,
        "shot_duration_iqr_ms": 500,
        "opening_3s_cut_count": 2,
    }


def _write_metrics(project_id: str, count: int, *, content_type: str = "vlog") -> None:
    """为项目写入指定数量的可信历史成片指标。

    参数:
        project_id: 指标所属项目 ID。
        count: 待写入指标数量。
        content_type: 指标所属内容类型。
    """
    for index in range(count):
        metric = _metric(project_id, f"{index}.mp4", content_type=content_type)
        server._write("finished_video_metrics", metric)


def _rule(profile: dict, dimension: StyleDimension) -> dict:
    """从画像字典中取得指定维度规则。

    参数:
        profile: MCP 返回的画像版本字典。
        dimension: 待查找的风格维度。

    返回:
        匹配的规则字典。
    """
    return next(item for item in profile["rules"] if item["dimension"] == dimension)


def test_learning_persists_observation_and_active_profiles(
    tmp_path: Path, monkeypatch
) -> None:
    """验证单条指标仅形成观察，三条指标形成激活规则并持久化证据。"""
    first = _project(tmp_path, monkeypatch, "一")
    second = _project(tmp_path, monkeypatch, "二")
    _write_metrics(first["id"], 1)
    _write_metrics(second["id"], 3)

    observation = server.project_learn_style(first["id"], "vlog")
    active = server.project_learn_style(second["id"], "vlog")

    assert (
        _rule(observation, StyleDimension.TARGET_DURATION)["status"]
        == StyleRuleStatus.OBSERVATION
    )
    assert (
        _rule(active, StyleDimension.TARGET_DURATION)["status"]
        == StyleRuleStatus.ACTIVE
    )
    assert server.style_get(second["id"]) == active
    assert server._list_records("style_evidence")


def test_repeat_learning_increments_version_and_list_is_project_isolated(
    tmp_path: Path, monkeypatch
) -> None:
    """验证重复学习递增不可变版本，列表仅返回当前项目摘要。"""
    first = _project(tmp_path, monkeypatch, "一")
    second = _project(tmp_path, monkeypatch, "二")
    _write_metrics(first["id"], 3)
    _write_metrics(second["id"], 3)
    version_one = server.project_learn_style(first["id"], "vlog")
    version_two = server.project_learn_style(first["id"], "vlog")
    server.project_learn_style(second["id"], "vlog")

    assert version_two["version"] == 2
    assert version_two["id"] != version_one["id"]
    assert {item["id"] for item in version_two["rules"]}.isdisjoint(
        item["id"] for item in version_one["rules"]
    )
    assert server.style_get(first["id"], version=1) == version_one
    assert server.style_list(first["id"])["profiles"] == [
        {
            "profile_id": "default",
            "content_type": "vlog",
            "current_version": 2,
            "current_version_id": version_two["id"],
            "source_video_count": 3,
        }
    ]


def test_revision_keeps_old_version_and_rejects_unknown_dimension(
    tmp_path: Path, monkeypatch
) -> None:
    """验证修订创建新版本并保留旧版本，未知维度被拒绝。"""
    project = _project(tmp_path, monkeypatch)
    _write_metrics(project["id"], 3)
    original = server.project_learn_style(project["id"], "vlog")

    revised = server.style_revise(
        project["id"], "default", "target_duration", {"median": 30_000}
    )
    disabled = server.style_revise(project["id"], "default", "music", disabled=True)

    assert revised["version"] == 2
    assert _rule(revised, StyleDimension.TARGET_DURATION)["value"] == {"median": 30_000}
    assert _rule(disabled, StyleDimension.MUSIC)["status"] == StyleRuleStatus.DISABLED
    assert server.style_get(project["id"], version=1) == original
    with pytest.raises(ValueError, match="未知风格维度"):
        server.style_revise(project["id"], "default", "unknown", disabled=True)


def test_learning_rejects_missing_cross_project_and_tampered_metrics(
    tmp_path: Path, monkeypatch
) -> None:
    """验证无指标、跨项目指标和当前项目篡改指标不会进入画像。"""
    first = _project(tmp_path, monkeypatch, "一")
    second = _project(tmp_path, monkeypatch, "二")
    _write_metrics(second["id"], 1)
    with pytest.raises(ValueError, match="没有目标内容类型"):
        server.project_learn_style(first["id"], "vlog")

    tampered = _metric(first["id"], "bad.mp4")
    tampered["video_id"] = "tampered"
    server._write("finished_video_metrics", tampered)
    with pytest.raises(ValueError, match="已被篡改"):
        server.project_learn_style(first["id"], "vlog")


def test_style_reads_reject_cross_project_and_tampered_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    """验证画像不能跨项目读取，且证据篡改被拒绝。"""
    first = _project(tmp_path, monkeypatch, "一")
    second = _project(tmp_path, monkeypatch, "二")
    _write_metrics(first["id"], 1)
    profile = server.project_learn_style(first["id"], "vlog")
    with pytest.raises(ValueError):
        server.style_get(second["id"])

    evidence = server._read("style_evidence", profile["evidence"][0]["id"])
    evidence["project_id"] = second["id"]
    server._write("style_evidence", evidence)
    with pytest.raises(ValueError, match="证据记录已被篡改"):
        server.style_get(first["id"])


def test_style_reads_reject_tampered_pointer_and_version(
    tmp_path: Path, monkeypatch
) -> None:
    """验证当前指针和不可变版本归属篡改均被拒绝。"""
    first = _project(tmp_path, monkeypatch, "一")
    second = _project(tmp_path, monkeypatch, "二")
    _write_metrics(first["id"], 1)
    profile = server.project_learn_style(first["id"], "vlog")
    pointer_id = server._style_pointer_id(first["id"], "default")
    pointer = server._read("style_profiles", pointer_id)
    pointer["current_version"] = 99
    server._write("style_profiles", pointer)
    with pytest.raises(ValueError, match="当前指针已被篡改"):
        server.style_get(first["id"])

    pointer["current_version"] = 1
    server._write("style_profiles", pointer)
    version = server._read("style_profile_versions", profile["id"])
    version["project_id"] = second["id"]
    server._write("style_profile_versions", version)
    with pytest.raises(ValueError, match="版本归属已被篡改"):
        server.style_get(first["id"])
