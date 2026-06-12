from __future__ import annotations

from pathlib import Path

import pytest

from video_agent.analysis import stable_segment_id
from video_agent.mcp import server


def _create_project(tmp_path: Path, monkeypatch, name: str) -> tuple[dict, dict]:
    """创建包含单个已索引视频素材的测试项目。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        name: 测试项目及目录名称。

    返回:
        项目记录和素材索引记录。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    materials_dir = tmp_path / name
    materials_dir.mkdir()
    source = materials_dir / "海边日落.mp4"
    source.write_bytes(b"video")
    project = server.project_create(name, str(materials_dir), str(tmp_path / f"{name}-output"))
    material = {
        "id": server._material_id(project["id"], source.name),
        "path": str(source),
        "relative_path": source.name,
        "duration_ms": 3000,
    }
    index = {"id": project["id"], "materials": [material]}
    server._write("materials", index)
    return project, index


def _write_segment(
    project_id: str,
    material_id: str,
    *,
    index: int = 0,
    start_ms: int = 0,
    end_ms: int = 1000,
    transcript: str | None = None,
) -> str:
    """写入素材检索测试使用的片段记录。

    参数:
        project_id: 片段所属项目 ID。
        material_id: 片段所属素材 ID。
        index: 片段在素材内的顺序。
        start_ms: 片段开始时间，单位为毫秒。
        end_ms: 片段结束时间，单位为毫秒。
        transcript: 可选的片段转录文本。

    返回:
        已写入片段的稳定 ID。
    """
    segment_id = stable_segment_id(material_id, index, start_ms, end_ms)
    server._write(
        "material_segments",
        {
            "id": segment_id,
            "project_id": project_id,
            "material_id": material_id,
            "index": index,
            "kind": "shot",
            "start_ms": start_ms,
            "end_ms": end_ms,
            "keyframe_path": "C:/private/keyframe.jpg",
            "transcript": transcript,
            "visual_summary": None,
            "visual_confidence": None,
            "labels": [],
        },
    )
    return segment_id


def test_material_search_returns_limited_safe_results(tmp_path: Path, monkeypatch) -> None:
    """验证素材片段检索排序、限量并仅返回安全字段。"""
    project, index = _create_project(tmp_path, monkeypatch, "project")
    material_id = index["materials"][0]["id"]
    matched_id = _write_segment(project["id"], material_id, transcript="sunset")
    _write_segment(project["id"], material_id, index=1, start_ms=1000, end_ms=2000)

    result = server.material_search(project["id"], "sunset", limit=1)

    assert result["results"] == [
        {
            "segment_id": matched_id,
            "material_id": material_id,
            "relative_path": "海边日落.mp4",
            "start_ms": 0,
            "end_ms": 1000,
            "score": 100,
            "selection_reason": "片段内容命中需求关键词：sunset",
            "matched_keywords": ["sunset"],
        }
    ]
    assert "关键词检索" in result["limitation"]
    assert "keyframe_path" not in result["results"][0]
    assert "path" not in result["results"][0]


def test_material_search_empty_result_reports_honest_limitation(tmp_path: Path, monkeypatch) -> None:
    """验证项目无片段时返回空结果和诚实限制说明。"""
    project, _ = _create_project(tmp_path, monkeypatch, "project")

    result = server.material_search(project["id"], "日落")

    assert result["results"] == []
    assert "没有可检索的素材片段" in result["limitation"]


def test_material_search_isolates_other_projects(tmp_path: Path, monkeypatch) -> None:
    """验证检索不会返回其他项目的可信片段。"""
    first, _ = _create_project(tmp_path, monkeypatch, "first")
    second, second_index = _create_project(tmp_path, monkeypatch, "second")
    _write_segment(second["id"], second_index["materials"][0]["id"], transcript="日落")

    result = server.material_search(first["id"], "日落")

    assert result["results"] == []


@pytest.mark.parametrize("tamper", ["index_path", "id", "material", "boundary"])
def test_material_search_rejects_tampered_segment_records(
    tmp_path: Path, monkeypatch, tamper: str
) -> None:
    """验证检索拒绝索引归属、素材引用或边界被篡改的记录。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        tamper: 待模拟的片段篡改类型。
    """
    project, index = _create_project(tmp_path, monkeypatch, "project")
    material_id = index["materials"][0]["id"]
    segment_id = _write_segment(project["id"], material_id)
    if tamper == "index_path":
        index["materials"][0]["relative_path"] = "tampered.mp4"
        server._write("materials", index)
    else:
        segment = server._read("material_segments", segment_id)
        if tamper == "id":
            server._delete("material_segments", segment_id)
            segment["id"] = "tampered_segment_id"
        elif tamper == "material":
            segment["material_id"] = "missing"
        else:
            segment["end_ms"] = 3001
        server._write("material_segments", segment)

    with pytest.raises(ValueError, match="已被篡改"):
        server.material_search(project["id"], "日落")


def test_material_search_rejects_non_positive_limit(tmp_path: Path, monkeypatch) -> None:
    """验证素材片段检索拒绝非正返回数量。"""
    project, _ = _create_project(tmp_path, monkeypatch, "project")

    with pytest.raises(ValueError, match="limit 必须大于零"):
        server.material_search(project["id"], "日落", limit=0)
