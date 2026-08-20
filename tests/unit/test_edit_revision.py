from pathlib import Path

import pytest

from video_agent.analysis import stable_segment_id
from video_agent.mcp import server


def _setup_edit(tmp_path: Path, monkeypatch) -> tuple[dict, dict, list[dict]]:
    """创建包含三个连续视频片段的测试剪辑。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。

    返回:
        测试项目、原剪辑和素材记录列表。
    """
    materials_dir = tmp_path / "materials"
    materials_dir.mkdir()
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create("修订测试", str(materials_dir), str(tmp_path / "output"))
    materials = []
    for index in range(3):
        relative_path = f"{index}.mp4"
        path = materials_dir / relative_path
        path.write_bytes(b"video")
        material = {
            "id": server._material_id(project["id"], relative_path),
            "path": str(path),
            "relative_path": relative_path,
            "duration_ms": 10_000,
            "streams": [{"type": "video", "width": 1920, "height": 1080}],
        }
        materials.append(material)
        segment = {
            "id": stable_segment_id(material["id"], 0, 2000, 8000),
            "project_id": project["id"],
            "material_id": material["id"],
            "index": 0,
            "kind": "shot",
            "start_ms": 2000,
            "end_ms": 8000,
            "keyframe_path": None,
            "transcript": None,
            "visual_summary": None,
            "visual_confidence": None,
            "labels": [],
        }
        server._write("material_segments", segment)
    server._write("materials", {"id": project["id"], "materials": materials})
    edit = server.edit_create(project["id"], "", max_clip_duration_ms=3000)
    return project, edit, materials


def _clips(edit: dict) -> list[dict]:
    """读取剪辑主视频轨片段。

    参数:
        edit: 待读取的剪辑记录。

    返回:
        主视频轨片段列表。
    """
    return edit["timeline"]["tracks"][0]["clips"]


def test_edit_revise_deletes_moves_and_keeps_original(tmp_path: Path, monkeypatch) -> None:
    """验证删除与调序创建新剪辑，原剪辑保持不变。"""
    _, original, _ = _setup_edit(tmp_path, monkeypatch)
    original_ids = [clip["id"] for clip in _clips(original)]

    revised = server.edit_revise(
        original["id"],
        "删掉第二段并把结尾放到开头",
        [
            {"operation": "delete", "clip_id": original_ids[1]},
            {
                "operation": "move",
                "clip_id": original_ids[2],
                "before_clip_id": original_ids[0],
            },
        ],
    )

    assert revised["id"] != original["id"]
    assert revised["parent_edit_id"] == original["id"]
    assert [clip["id"] for clip in _clips(revised)] == [original_ids[2], original_ids[0]]
    assert [clip["timeline_start_ms"] for clip in _clips(revised)] == [0, 3000]
    assert server._read("edits", original["id"]) == original


def test_edit_revise_trims_and_replaces_with_trusted_segment(tmp_path: Path, monkeypatch) -> None:
    """验证裁剪和可信片段替换使用安全边界并重新连续排布。"""
    project, original, materials = _setup_edit(tmp_path, monkeypatch)
    clips = _clips(original)
    replacement_id = stable_segment_id(materials[2]["id"], 0, 2000, 8000)

    revised = server.edit_revise(
        original["id"],
        "缩短开头并替换第二段",
        [
            {
                "operation": "trim",
                "clip_id": clips[0]["id"],
                "source_start_ms": 1000,
                "duration_ms": 1200,
            },
            {
                "operation": "replace",
                "clip_id": clips[1]["id"],
                "segment_id": replacement_id,
                "duration_ms": 2000,
            },
        ],
    )

    revised_clips = _clips(revised)
    assert revised_clips[0]["source_start_ms"] == 1000
    assert revised_clips[0]["duration_ms"] == 1200
    assert revised_clips[1]["source"] == materials[2]["path"]
    assert revised_clips[1]["source_start_ms"] == 2000
    assert revised_clips[1]["duration_ms"] == 2000
    assert revised_clips[1]["timeline_start_ms"] == 1200
    assert revised["project_id"] == project["id"]


@pytest.mark.parametrize(
    ("operations", "message"),
    [
        ([], "不能为空"),
        ([{"operation": "delete", "clip_id": "missing"}], "不存在"),
        (
            [{"operation": "replace", "clip_id": "clip-1", "segment_id": "missing"}],
            "可信替换片段不存在",
        ),
        (
            [{"operation": "trim", "clip_id": "clip-1", "source_start_ms": 9000, "duration_ms": 2000}],
            "越过可信素材时长",
        ),
    ],
)
def test_edit_revise_rejects_invalid_operations(
    tmp_path: Path, monkeypatch, operations: list[dict], message: str
) -> None:
    """验证无效、未知或越界修订操作被明确拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        operations: 待提交的无效修订操作。
        message: 预期错误消息片段。
    """
    _, original, _ = _setup_edit(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match=message):
        server.edit_revise(original["id"], "测试错误操作", operations)


def test_edit_revise_rejects_empty_result(tmp_path: Path, monkeypatch) -> None:
    """验证删除全部视频片段会被拒绝。"""
    _, original, _ = _setup_edit(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match="不能为空"):
        server.edit_revise(
            original["id"],
            "删除全部",
            [{"operation": "delete", "clip_id": clip["id"]} for clip in _clips(original)],
        )


def _add_subtitle_track(edit: dict) -> dict:
    """为测试剪辑补充与三个视频片段逐一对应的字幕轨。

    参数:
        edit: 待补充字幕轨的剪辑记录。

    返回:
        包含字幕轨的剪辑记录副本。
    """
    updated = edit.copy()
    updated["timeline"] = edit["timeline"].copy()
    updated["timeline"]["tracks"] = [
        *edit["timeline"]["tracks"],
        {
            "id": "subtitle-main",
            "type": "subtitle",
            "clips": [
                {
                    "id": f"subtitle-{index}",
                    "text": f"第{index + 1}句",
                    "timeline_start_ms": index * 3000 + 200,
                    "duration_ms": 2400,
                }
                for index in range(3)
            ],
        },
    ]
    server._write("edits", updated)
    return updated


def _subtitle_clips(edit: dict) -> list[dict]:
    """读取剪辑的字幕轨片段。

    参数:
        edit: 待读取的剪辑记录。

    返回:
        字幕轨片段列表。
    """
    return next(
        track["clips"] for track in edit["timeline"]["tracks"] if track["type"] == "subtitle"
    )


def test_edit_revise_moves_and_deletes_associated_subtitles(
    tmp_path: Path, monkeypatch
) -> None:
    """验证视频删除和调序时关联字幕同步删除并移动。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _, original, _ = _setup_edit(tmp_path, monkeypatch)
    original = _add_subtitle_track(original)
    clip_ids = [clip["id"] for clip in _clips(original)]

    revised = server.edit_revise(
        original["id"],
        "删除第二句并把第三句移到开头",
        [
            {"operation": "delete", "clip_id": clip_ids[1]},
            {"operation": "move", "clip_id": clip_ids[2], "before_clip_id": clip_ids[0]},
        ],
    )

    assert [clip["text"] for clip in _subtitle_clips(revised)] == ["第3句", "第1句"]
    assert [clip["timeline_start_ms"] for clip in _subtitle_clips(revised)] == [200, 3200]


def test_edit_revise_trims_associated_subtitles(tmp_path: Path, monkeypatch) -> None:
    """验证视频从中间裁短时字幕按保留范围裁剪并重置时间。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _, original, _ = _setup_edit(tmp_path, monkeypatch)
    original = _add_subtitle_track(original)
    first_clip = _clips(original)[0]

    revised = server.edit_revise(
        original["id"],
        "裁掉第一句两端",
        [
            {
                "operation": "trim",
                "clip_id": first_clip["id"],
                "source_start_ms": first_clip["source_start_ms"] + 1000,
                "duration_ms": 1200,
            }
        ],
    )

    subtitles = _subtitle_clips(revised)
    assert subtitles[0]["text"] == "第1句"
    assert subtitles[0]["timeline_start_ms"] == 0
    assert subtitles[0]["duration_ms"] == 1200
    assert subtitles[1]["timeline_start_ms"] == 1400
