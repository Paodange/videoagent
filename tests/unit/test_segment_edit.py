from pathlib import Path

import pytest

from video_agent.analysis import stable_segment_id
from video_agent.mcp import server


def _setup_project(tmp_path: Path, monkeypatch, names: list[str]) -> tuple[dict, list[dict]]:
    """创建带可信视频素材索引的测试项目。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        names: 待创建的视频素材相对文件名。

    返回:
        测试项目记录和视频素材索引记录。
    """
    materials_dir = tmp_path / "materials"
    materials_dir.mkdir()
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create("片段剪辑测试", str(materials_dir), str(tmp_path / "output"))
    materials = []
    for name in names:
        path = materials_dir / name
        path.write_bytes(b"video")
        materials.append(
            {
                "id": server._material_id(project["id"], name),
                "path": str(path),
                "relative_path": name,
                "duration_ms": 10_000,
                "streams": [{"type": "video", "width": 1920, "height": 1080}],
            }
        )
    server._write("materials", {"id": project["id"], "materials": materials})
    return project, materials


def _write_segment(
    project_id: str,
    material_id: str,
    index: int,
    start_ms: int,
    end_ms: int,
    *,
    transcript: str | None = None,
) -> dict:
    """写入测试使用的可信素材片段。

    参数:
        project_id: 片段所属项目 ID。
        material_id: 片段所属素材 ID。
        index: 片段在素材内的顺序。
        start_ms: 片段开始时间，单位为毫秒。
        end_ms: 片段结束时间，单位为毫秒。
        transcript: 可选的片段转录文本。

    返回:
        已持久化的片段记录。
    """
    segment = {
        "id": stable_segment_id(material_id, index, start_ms, end_ms),
        "project_id": project_id,
        "material_id": material_id,
        "index": index,
        "kind": "shot",
        "start_ms": start_ms,
        "end_ms": end_ms,
        "keyframe_path": None,
        "transcript": transcript,
        "visual_summary": None,
        "visual_confidence": None,
        "labels": [],
    }
    return server._write("material_segments", segment)


def test_edit_create_uses_ranked_trusted_segment_boundaries(tmp_path: Path, monkeypatch) -> None:
    """验证创建剪辑按可信片段排序，并使用片段源边界和安全证据。"""
    project, materials = _setup_project(tmp_path, monkeypatch, ["city.mp4", "beach.mp4"])
    _write_segment(project["id"], materials[0]["id"], 0, 1000, 7000, transcript="busy city")
    beach = _write_segment(
        project["id"], materials[1]["id"], 0, 2500, 9000, transcript="sunset beach"
    )

    edit = server.edit_create(project["id"], "sunset beach", max_clip_duration_ms=3000)
    clip = edit["timeline"]["tracks"][0]["clips"][0]
    evidence = edit["selection_evidence"][0]

    assert clip["source"] == materials[1]["path"]
    assert clip["source_start_ms"] == 2500
    assert clip["duration_ms"] == 3000
    assert edit["selection_method"] == "segment_search"
    assert evidence == {
        "candidate_type": "segment",
        "material_id": materials[1]["id"],
        "relative_path": "beach.mp4",
        "score": 200,
        "selection_reason": "片段内容命中需求关键词：sunset, beach",
        "matched_keywords": ["sunset", "beach"],
        "segment_id": beach["id"],
        "start_ms": 2500,
        "end_ms": 9000,
    }
    assert "可信 material_segments" in edit["limitations"][0]


def test_edit_create_rejects_tampered_current_project_segment(tmp_path: Path, monkeypatch) -> None:
    """验证当前项目片段越过素材时长时创建剪辑会拒绝该篡改记录。"""
    project, materials = _setup_project(tmp_path, monkeypatch, ["source.mp4"])
    _write_segment(project["id"], materials[0]["id"], 0, 9000, 11_000)

    with pytest.raises(ValueError, match="片段记录已被篡改"):
        server.edit_create(project["id"], "测试")


def test_edit_create_ignores_cross_project_segments_and_falls_back(
    tmp_path: Path, monkeypatch
) -> None:
    """验证跨项目片段不被消费，当前项目无片段时保持整素材降级。"""
    project, materials = _setup_project(tmp_path, monkeypatch, ["source.mp4"])
    _write_segment("project_other", materials[0]["id"], 0, 1000, 2000, transcript="match")

    edit = server.edit_create(project["id"], "match")
    evidence = edit["selection_evidence"][0]

    assert edit["selection_method"] == "keyword_fallback"
    assert evidence["candidate_type"] == "material"
    assert evidence["material_id"] == materials[0]["id"]
    assert evidence["relative_path"] == "source.mp4"
    assert "path" not in evidence
    assert edit["timeline"]["tracks"][0]["clips"][0]["source_start_ms"] == 0
    assert "降级为整素材选材" in edit["limitations"][0]
