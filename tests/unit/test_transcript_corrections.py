from __future__ import annotations

from pathlib import Path
from time import monotonic, sleep

from video_agent.mcp import server
from video_agent.media.probe import MediaInfo, MediaStream


def _probe(path: Path) -> MediaInfo:
    """构造逐句校正测试使用的三秒视频信息。

    参数:
        path: 被探测的测试视频路径。

    返回:
        包含视频和音频流的固定媒体信息。
    """
    return MediaInfo(
        path=path,
        size_bytes=path.stat().st_size,
        duration_ms=3000,
        format_name="mp4",
        streams=[
            MediaStream(index=0, type="video", width=1920, height=1080),
            MediaStream(index=1, type="audio"),
        ],
    )


def _wait(task_id: str) -> dict:
    """等待测试后端异步任务完成。

    参数:
        task_id: 待轮询任务 ID。

    返回:
        已完成的任务记录。

    异常:
        AssertionError: 五秒内任务没有完成时抛出。
    """
    deadline = monotonic() + 5
    while monotonic() < deadline:
        task = server.task_get_status(task_id)
        if task["status"] == "completed":
            return task
        sleep(0.01)
    raise AssertionError(f"任务未按时完成: {task_id}")


def _project_with_transcript(tmp_path: Path, monkeypatch) -> tuple[dict, dict]:
    """创建包含两句自动转录的测试项目。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。

    返回:
        已创建项目和视频素材记录。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "speech.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _probe)
    project = server.project_create("转录校正", str(materials), str(tmp_path / "output"))
    _wait(server.project_scan_materials(project["id"])["id"])
    material = server._read("materials", project["id"])["materials"][0]
    server._write(
        "material_transcripts",
        {
            "id": material["id"],
            "project_id": project["id"],
            "material_id": material["id"],
            "spans": [
                {"start_ms": 0, "end_ms": 1200, "text": "招聘工城市。"},
                {"start_ms": 1400, "end_ms": 2600, "text": "这句不需要。"},
            ],
        },
    )
    return project, material


def test_updates_and_restores_manual_transcript_text(tmp_path: Path, monkeypatch) -> None:
    """验证人工校正文案可读取、保存并恢复自动识别原文。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, material = _project_with_transcript(tmp_path, monkeypatch)

    updated = server.project_update_transcript_span(
        project["id"], material["id"], 0, "招聘工程师。", "preferred"
    )
    transcripts = server.project_get_material_transcripts(project["id"])

    assert updated["text"] == "招聘工程师。"
    assert updated["selection_preference"] == "preferred"
    assert transcripts["materials"][0]["spans"][0]["original_text"] == "招聘工城市。"
    assert transcripts["materials"][0]["spans"][0]["text"] == "招聘工程师。"
    restored = server.project_update_transcript_span(
        project["id"], material["id"], 0, None, "normal"
    )
    assert restored["text"] == "招聘工城市。"
    assert restored["manually_corrected"] is False


def test_corrected_and_excluded_spans_drive_subtitles(tmp_path: Path, monkeypatch) -> None:
    """验证人工校正文案参与字幕生成，禁止句不会进入逻辑候选。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, material = _project_with_transcript(tmp_path, monkeypatch)
    server.project_update_transcript_span(
        project["id"], material["id"], 0, "招聘工程师。", "preferred"
    )
    server.project_update_transcript_span(
        project["id"], material["id"], 1, None, "excluded"
    )

    edit = server.edit_create_logical(project["id"], "制作招聘口播")
    subtitles = next(
        track for track in edit["timeline"]["tracks"] if track["type"] == "subtitle"
    )

    assert [clip["text"] for clip in subtitles["clips"]] == ["招聘工程师。"]
