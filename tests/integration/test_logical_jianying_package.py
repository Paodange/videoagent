from __future__ import annotations

import json
import subprocess
from pathlib import Path
from time import monotonic, sleep

from video_agent.adapters.jianying import prepare_import_package
from video_agent.mcp import server
from video_agent.timeline import Timeline


def _create_talking_head_video(path: Path) -> None:
    """创建包含连续原声的测试口播视频。

    参数:
        path: 测试视频输出路径。
    """
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x240:d=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=660:duration=3",
            "-shortest",
            "-y",
            str(path),
        ],
        check=True,
        timeout=30,
    )


def _wait_task(task_id: str) -> dict:
    """等待测试后台任务进入终态。

    参数:
        task_id: 待等待的任务 ID。

    返回:
        已完成的任务记录。

    异常:
        TimeoutError: 任务未在测试时限内结束时抛出。
    """
    deadline = monotonic() + 10
    while monotonic() < deadline:
        task = server.task_get_status(task_id)
        if task["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            return task
        sleep(0.01)
    raise TimeoutError(task_id)


def test_logical_edit_generates_editable_jianying_package(
    tmp_path: Path, monkeypatch
) -> None:
    """验证有声口播从可信逐句转录生成独立视频、原声和字幕导入包。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    source = materials / "speech.mp4"
    _create_talking_head_video(source)
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    for name in (
        "VIDEO_AGENT_MODEL_BASE_URL",
        "VIDEO_AGENT_MODEL",
        "VIDEO_AGENT_MODEL_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    project = server.project_create("逻辑口播", str(materials), str(tmp_path / "output"))
    scan = _wait_task(server.project_scan_materials(project["id"])["id"])
    assert scan["status"] == "completed"
    material = server._read("materials", project["id"])["materials"][0]
    server._write(
        "material_transcripts",
        {
            "id": material["id"],
            "project_id": project["id"],
            "material_id": material["id"],
            "spans": [
                {"start_ms": 0, "end_ms": 800, "text": "为什么混剪会显得很乱？"},
                {"start_ms": 900, "end_ms": 1700, "text": "因为没有保护完整句。"},
                {"start_ms": 1800, "end_ms": 2600, "text": "所以要先规划整片逻辑。"},
            ],
        },
    )

    edit = server.edit_create_logical(
        project["id"], "解释怎样让混剪更连贯", target_duration_ms=3000
    )
    package = prepare_import_package(
        Timeline.model_validate(edit["timeline"]), tmp_path / "jianying-package"
    )
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    subtitles = (package / manifest["subtitle"]["file"]).read_text(encoding="utf-8")

    assert edit["logical_plan"]["actual_duration_ms"] == 2400
    assert len(manifest["video_clips"]) == 3
    assert len(manifest["source_audio_clips"]) == 3
    assert [item["video_clip_id"] for item in manifest["source_audio_clips"]] == [
        "clip-1",
        "clip-2",
        "clip-3",
    ]
    assert "为什么混剪会显得很乱？" in subtitles
    assert "因为没有保护完整句。" in subtitles
    assert "所以要先规划整片逻辑。" in subtitles
