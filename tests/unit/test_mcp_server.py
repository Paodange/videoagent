from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest

from video_agent.mcp import server
from video_agent.editing.speech import SpeechPassage
from video_agent.media.probe import MediaInfo, MediaStream


class _FakeSemanticGateway:
    """提供 MCP 语义选材集成测试使用的固定排序。"""

    def __init__(self, config) -> None:
        """初始化假模型网关。

        参数:
            config: MCP Server 传入的模型配置。
        """

    def rank_materials(self, requirement: str, candidates: list[dict]) -> list[dict]:
        """返回第二项优先的固定排序。

        参数:
            requirement: 用户剪辑需求。
            candidates: 服务端生成的素材候选。

        返回:
            第二项优先的完整排序。
        """
        return [
            {"id": candidates[1]["id"], "score": 90, "reason": "模型认为更符合需求"},
            {"id": candidates[0]["id"], "score": 10, "reason": "模型认为相关性较弱"},
        ]


class _FakeNarrativeGateway:
    """提供逻辑叙事集成测试使用的固定结构化方案。"""

    calls: list[dict] = []

    def __init__(self, config) -> None:
        """初始化假叙事模型网关。

        参数:
            config: MCP Server 传入的模型配置。
        """

    def plan_narrative(
        self,
        requirement: str,
        target_duration_ms: int,
        candidates: list[dict],
        previous_passage_ids: list[str] | None = None,
        variation_index: int = 0,
    ) -> dict:
        """选择首尾候选构成开场和结论。

        参数:
            requirement: 用户成片需求。
            target_duration_ms: 目标成片时长，单位毫秒。
            candidates: 服务端提供的可信完整句候选。
            previous_passage_ids: 上一版方案候选ID。
            variation_index: 当前备选方案序号。

        返回:
            仅引用候选ID的固定叙事方案。
        """
        self.calls.append(
            {
                "previous_passage_ids": previous_passage_ids,
                "variation_index": variation_index,
            }
        )
        return {
            "slots": [
                {
                    "role": "hook",
                    "passage_id": candidates[0]["id"],
                    "reason": "提出问题",
                },
                {
                    "role": "conclusion",
                    "passage_id": candidates[-1]["id"],
                    "reason": "给出结论",
                },
            ],
            "missing_roles": ["example"],
            "reshoot_suggestions": ["补充一个具体案例"],
        }


def _fake_probe(path: Path) -> MediaInfo:
    """构造测试使用的视频探测结果。

    参数:
        path: 被探测的测试媒体路径。

    返回:
        固定三秒视频媒体信息。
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


def _fake_render(timeline, output: Path) -> Path:
    """模拟成功渲染预览。

    参数:
        timeline: 测试传入的统一时间线。
        output: 预览输出路径。

    返回:
        预览输出绝对路径。
    """
    return output.resolve()


def _outside_render(timeline, output: Path) -> Path:
    """模拟渲染器返回授权输出目录外的路径。

    参数:
        timeline: 测试传入的统一时间线。
        output: 预览输出路径。

    返回:
        位于授权输出目录同级的越权路径。
    """
    return output.parent.parent / "outside.mp4"


def _broken_probe(path: Path) -> MediaInfo:
    """模拟媒体探测失败。

    参数:
        path: 被探测的测试媒体路径。

    返回:
        此函数始终抛出异常，不会返回。

    异常:
        RuntimeError: 每次调用均抛出。
    """
    raise RuntimeError("损坏")


def _wait_task(task_id: str, expected: set[str] | None = None) -> dict:
    """等待异步任务进入指定状态。

    参数:
        task_id: 待等待任务 ID。
        expected: 允许返回的状态集合；默认等待任一最终状态。

    返回:
        达到指定状态的任务记录。

    异常:
        AssertionError: 五秒内未达到指定状态时抛出。
    """
    expected = expected or {"completed", "failed", "cancelled"}
    deadline = monotonic() + 5
    while monotonic() < deadline:
        task = server.task_get_status(task_id)
        if task["status"] in expected:
            return task
        sleep(0.01)
    raise AssertionError(f"任务未在期限内进入状态: {expected}")


def _write_raw_task(
    data_dir: Path, task_id: str, status: str, cancel_requested: bool = False
) -> None:
    """绕过服务首次访问逻辑写入模拟重启遗留任务。

    参数:
        data_dir: 测试使用的 MCP 数据目录。
        task_id: 模拟任务 ID。
        status: 模拟任务状态。
        cancel_requested: 是否模拟用户已提交取消请求。

    异常:
        OSError: 测试任务目录或记录无法写入时抛出。
    """
    tasks_dir = data_dir / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    (tasks_dir / f"{task_id}.json").write_text(
        json.dumps(
            {
                "id": task_id,
                "status": status,
                "cancel_requested": cancel_requested,
                "message": "旧状态",
                "result": {"stale": True},
            }
        ),
        encoding="utf-8",
    )


def test_server_restart_closes_orphaned_tasks_without_replay(
    tmp_path: Path, monkeypatch
) -> None:
    """验证服务重启后安全收口遗留执行态任务，且取消请求优先。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "data"
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(data_dir))
    _write_raw_task(data_dir, "queued", "queued")
    _write_raw_task(data_dir, "running", "running")
    _write_raw_task(data_dir, "requested", "cancel_requested")
    _write_raw_task(data_dir, "flagged", "running", cancel_requested=True)
    _write_raw_task(data_dir, "completed", "completed")

    queued = server.task_get_status("queued")
    running = server.task_get_status("running")
    requested = server.task_get_status("requested")
    flagged = server.task_get_status("flagged")
    completed = server.task_get_status("completed")

    assert queued["status"] == running["status"] == "interrupted"
    assert requested["status"] == flagged["status"] == "cancelled"
    assert requested["result"] is None
    assert "重启" in requested["restart_reason"]
    assert completed["status"] == "completed"
    assert completed["result"] == {"stale": True}
    assert server.task_cancel("queued")["status"] == "interrupted"


def test_server_restart_recovery_is_thread_safe_and_runs_once(
    tmp_path: Path, monkeypatch
) -> None:
    """验证同一数据目录的并发首次访问只执行一次恢复扫描。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "data"
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(data_dir))
    _write_raw_task(data_dir, "orphaned", "running")

    with ThreadPoolExecutor(max_workers=8) as executor:
        records = list(
            executor.map(lambda _: server.task_get_status("orphaned"), range(16))
        )

    assert {record["status"] for record in records} == {"interrupted"}
    server._write(
        "tasks",
        {"id": "orphaned", "status": "queued", "cancel_requested": False},
    )

    # 当前进程中新产生的排队任务不能被误判为重启遗留任务。
    assert server.task_get_status("orphaned")["status"] == "queued"


def test_record_helpers_use_sqlite_and_list_records(
    tmp_path: Path, monkeypatch
) -> None:
    """验证 MCP 记录兼容方法使用 SQLite 并按 ID 列出记录。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "data"
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(data_dir))

    server._write("examples", {"id": "b", "value": 2})
    server._write("examples", {"id": "a", "value": 1})

    assert server._read("examples", "a") == {"id": "a", "value": 1}
    assert server._list_records("examples") == [
        {"id": "a", "value": 1},
        {"id": "b", "value": 2},
    ]
    assert (data_dir / "records.sqlite3").is_file()
    assert not (data_dir / "examples").exists()


def test_project_scan_edit_and_task_status(tmp_path: Path, monkeypatch) -> None:
    """验证创建项目、扫描素材、创建剪辑和查询任务的最小闭环。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "a.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)

    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    task = server.project_scan_materials(project["id"])
    completed = _wait_task(task["id"])
    edit = server.edit_create(project["id"], "制作一个短视频")

    assert task["status"] == "queued"
    assert completed["status"] == "completed"
    assert completed["result"]["count"] == 1
    assert completed["phase"] == "scan"
    assert completed["current"] == completed["total"] == 1
    assert edit["timeline"]["tracks"][0]["clips"][0]["source"] == str(
        materials / "a.mp4"
    )
    assert edit["timeline"]["tracks"][0]["clips"][0]["include_source_audio"] is True
    assert edit["selection_evidence"][0]["score"] == 0
    assert edit["selection_method"] == "keyword_fallback"
    assert edit["fallback_reason"] == "模型网关未配置"


def test_project_suggest_creation_uses_trusted_passage_excerpts(monkeypatch) -> None:
    """验证素材建议只向模型发送本地可信候选字幕。

    参数:
        monkeypatch: pytest提供的运行时替换工具。
    """
    passages = [
        SpeechPassage(
            id="passage-1",
            material_id="material-1",
            sentence_ids=("sentence-1",),
            start_ms=0,
            end_ms=3000,
            text="我从新人逐渐成长为项目负责人。",
        )
    ]
    calls = []

    class SuggestionGateway:
        """记录素材建议输入的测试模型网关。"""

        def suggest_creation(
            self, requirement: str, current: dict, transcript_excerpts: list[dict]
        ) -> dict:
            """返回固定建议并记录可信字幕输入。

            参数:
                requirement: 用户创作需求。
                current: 当前创作参数。
                transcript_excerpts: 服务端可信字幕摘录。

            返回:
                固定结构化创作建议。
            """
            calls.append((requirement, current, transcript_excerpts))
            return {
                "themes": ["团队成长"],
                "target_duration_ms": 30000,
                "narratives": ["故事弧线"],
                "reason": "素材包含成长过程。",
            }

    monkeypatch.setattr(
        server,
        "_load_logical_context",
        lambda *args: ({"id": "project-1"}, Path("."), {}, [], passages),
    )
    monkeypatch.setattr(
        server, "_create_model_gateway", lambda: (SuggestionGateway(), None)
    )

    result = server.project_suggest_creation(
        "project-1", "突出成长", "招聘", 20000, "故事叙述"
    )

    assert result["themes"] == ["团队成长"]
    assert result["source_candidate_count"] == 1
    assert result["model_call"]["status"] == "succeeded"
    assert calls[0][2] == [
        {
            "id": "passage-1",
            "text": "我从新人逐渐成长为项目负责人。",
            "duration_ms": 3000,
        }
    ]


def test_edit_create_uses_and_persists_requirement_selection(
    tmp_path: Path, monkeypatch
) -> None:
    """验证创建剪辑时使用需求选材排序并持久化选择证据。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    city = materials / "city.mp4"
    beach = materials / "海边日落.mp4"
    city.write_bytes(b"video")
    beach.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])

    edit = server.edit_create(project["id"], "制作海边日落视频")
    persisted = server._read("edits", edit["id"])

    assert edit["timeline"]["tracks"][0]["clips"][0]["source"] == str(beach)
    assert edit["selection_evidence"][0]["relative_path"] == "海边日落.mp4"
    assert "path" not in edit["selection_evidence"][0]
    assert edit["selection_evidence"][0]["score"] == 100
    assert persisted["selection_evidence"] == edit["selection_evidence"]
    assert persisted["selection_method"] == "keyword_fallback"
    assert persisted["fallback_reason"] == "模型网关未配置"


def test_edit_create_logical_builds_complete_sentence_video_and_subtitles(
    tmp_path: Path, monkeypatch
) -> None:
    """验证逻辑粗剪按完整句生成同步视频轨、原声和字幕轨。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    source = materials / "speech.mp4"
    source.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "口播项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    material = server._read("materials", project["id"])["materials"][0]
    server._write(
        "material_transcripts",
        {
            "id": material["id"],
            "project_id": project["id"],
            "material_id": material["id"],
            "spans": [
                {"start_ms": 0, "end_ms": 800, "text": "为什么混剪会乱？"},
                {"start_ms": 900, "end_ms": 1700, "text": "因为没有保护完整句。"},
                {"start_ms": 1800, "end_ms": 2600, "text": "所以要先规划逻辑。"},
            ],
        },
    )

    edit = server.edit_create_logical(
        project["id"], "解释如何让混剪更连贯", target_duration_ms=3000
    )

    tracks = {track["type"]: track for track in edit["timeline"]["tracks"]}
    assert edit["planning_method"] == "deterministic_fallback"
    assert [clip["source_start_ms"] for clip in tracks["video"]["clips"]] == [
        0,
        900,
        1800,
    ]
    assert all(clip["include_source_audio"] for clip in tracks["video"]["clips"])
    assert [clip["text"] for clip in tracks["subtitle"]["clips"]] == [
        "为什么混剪会乱？",
        "因为没有保护完整句。",
        "所以要先规划逻辑。",
    ]
    assert [clip["timeline_start_ms"] for clip in tracks["subtitle"]["clips"]] == [
        0,
        800,
        1600,
    ]
    assert [item["role"] for item in edit["selection_evidence"]] == [
        "hook",
        "point",
        "conclusion",
    ]


def test_edit_create_logical_uses_only_selected_materials(
    tmp_path: Path, monkeypatch
) -> None:
    """验证素材篮选择会限制叙事候选和最终视频来源。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "exclude.mp4").write_bytes(b"exclude")
    (materials / "include.mp4").write_bytes(b"include")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "选择素材项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    indexed = server._read("materials", project["id"])["materials"]
    for material in indexed:
        server._write(
            "material_transcripts",
            {
                "id": material["id"],
                "project_id": project["id"],
                "material_id": material["id"],
                "spans": [
                    {
                        "start_ms": 0,
                        "end_ms": 1000,
                        "text": f"这是{material['relative_path']}的完整句。",
                    }
                ],
            },
        )
    included = next(
        item for item in indexed if item["relative_path"] == "include.mp4"
    )

    edit = server.edit_create_logical(
        project["id"],
        "只使用选中的素材",
        selected_material_ids=[included["id"]],
    )

    video_track = next(
        track for track in edit["timeline"]["tracks"] if track["type"] == "video"
    )
    assert {Path(clip["source"]).name for clip in video_track["clips"]} == {
        "include.mp4"
    }


def test_edit_create_logical_clamps_small_transcript_end_overrun(
    tmp_path: Path, monkeypatch
) -> None:
    """验证识别器的极小尾部时间差会钳制到媒体结尾，明显越界仍被拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "speech.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "口播项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    material = server._read("materials", project["id"])["materials"][0]
    transcript = {
        "id": material["id"],
        "project_id": project["id"],
        "material_id": material["id"],
        "spans": [{"start_ms": 0, "end_ms": 3400, "text": "这是完整的一句话。"}],
    }
    server._write("material_transcripts", transcript)

    edit = server.edit_create_logical(project["id"], "制作逻辑口播")

    tracks = {track["type"]: track for track in edit["timeline"]["tracks"]}
    assert tracks["video"]["clips"][0]["duration_ms"] == 3000
    assert tracks["subtitle"]["clips"][0]["duration_ms"] == 3000

    transcript["spans"][0]["end_ms"] = 3600
    server._write("material_transcripts", transcript)
    with pytest.raises(ValueError, match="转录时间范围不可信"):
        server.edit_create_logical(project["id"], "制作逻辑口播")


def test_edit_create_logical_drops_small_whisper_tail_after_media_end(
    tmp_path: Path, monkeypatch
) -> None:
    """验证Whisper在媒体结尾后生成的轻微尾句会被丢弃而不阻塞整段素材。

    参数:
        tmp_path: pytest提供的临时目录。
        monkeypatch: pytest提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "speech.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "口播项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    material = server._read("materials", project["id"])["materials"][0]
    transcript = {
        "id": material["id"],
        "project_id": project["id"],
        "material_id": material["id"],
        "spans": [
            {"start_ms": 0, "end_ms": 2800, "text": "这是视频内的可靠完整句。"},
            {"start_ms": 3040, "end_ms": 5040, "text": "这是识别器生成的越界尾句。"},
        ],
    }
    server._write("material_transcripts", transcript)

    edit = server.edit_create_logical(project["id"], "制作逻辑口播")

    subtitles = next(
        track for track in edit["timeline"]["tracks"] if track["type"] == "subtitle"
    )
    assert [clip["text"] for clip in subtitles["clips"]] == ["这是视频内的可靠完整句。"]

    transcript["spans"][-1]["end_ms"] = 7040
    server._write("material_transcripts", transcript)
    with pytest.raises(ValueError, match="转录时间范围不可信"):
        server.edit_create_logical(project["id"], "制作逻辑口播")


def test_edit_create_logical_requires_trusted_transcripts(
    tmp_path: Path, monkeypatch
) -> None:
    """验证没有逐句转录时拒绝伪造逻辑口播剪辑。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。

    异常:
        ValueError: 项目没有可靠逐句转录时抛出。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "speech.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "口播项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])

    with pytest.raises(ValueError, match="逐句转录"):
        server.edit_create_logical(project["id"], "制作逻辑口播")


def test_edit_plan_logical_waits_for_confirmation_before_creating_edit(
    tmp_path: Path, monkeypatch
) -> None:
    """验证AI先生成含原文和理由的方案，确认后才创建视频时间线。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "question.mp4").write_bytes(b"video")
    (materials / "answer.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "http://unused/v1")
    monkeypatch.setenv("VIDEO_AGENT_MODEL", "fake-model")
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "OpenAICompatibleModelGateway", _FakeNarrativeGateway)
    _FakeNarrativeGateway.calls = []
    project = server.project_create("AI叙事", str(materials), str(tmp_path / "output"))
    _wait_task(server.project_scan_materials(project["id"])["id"])
    indexed = server._read("materials", project["id"])["materials"]
    for index, material in enumerate(indexed):
        server._write(
            "material_transcripts",
            {
                "id": material["id"],
                "project_id": project["id"],
                "material_id": material["id"],
                "spans": [
                    {
                        "start_ms": 0,
                        "end_ms": 1200,
                        "text": "为什么视频需要逻辑？"
                        if index == 0
                        else "因为逻辑让观点更连贯。",
                    }
                ],
            },
        )

    plan = server.edit_plan_logical(
        project["id"], "解释视频逻辑", target_duration_ms=3000, require_model=True
    )

    assert plan["status"] == "awaiting_confirmation"
    assert plan["planning_method"] == "model_narrative"
    assert plan["model_call"]["status"] == "succeeded"
    assert server._read("model_calls", plan["model_call"]["id"]) == plan["model_call"]
    assert [slot["role"] for slot in plan["slots"]] == ["hook", "conclusion"]
    assert [slot["text"] for slot in plan["slots"]] == [
        "为什么视频需要逻辑？",
        "因为逻辑让观点更连贯。",
    ]
    assert server._list_records("edits") == []

    alternative = server.edit_plan_logical(
        project["id"],
        "解释视频逻辑",
        target_duration_ms=3000,
        require_model=True,
        previous_plan_id=plan["id"],
    )

    assert alternative["previous_plan_id"] == plan["id"]
    assert alternative["variation_index"] == 1
    assert _FakeNarrativeGateway.calls[-1] == {
        "previous_passage_ids": [slot["passage_id"] for slot in plan["slots"]],
        "variation_index": 1,
    }

    edit = server.edit_create_from_logical_plan(plan["id"])

    assert edit["narrative_plan_id"] == plan["id"]
    assert len(edit["timeline"]["tracks"][0]["clips"]) == 2
    assert server._read("narrative_plans", plan["id"])["status"] == "confirmed"
    with pytest.raises(ValueError, match="已经确认"):
        server.edit_create_from_logical_plan(plan["id"])


def test_edit_plan_logical_rejects_fallback_when_ai_is_required(
    tmp_path: Path, monkeypatch
) -> None:
    """验证AI必用模式在模型未配置时停止，而不是静默采用规则方案。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "speech.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("VIDEO_AGENT_MODEL_BASE_URL", raising=False)
    monkeypatch.delenv("VIDEO_AGENT_MODEL", raising=False)
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create("必须AI", str(materials), str(tmp_path / "output"))
    _wait_task(server.project_scan_materials(project["id"])["id"])
    material = server._read("materials", project["id"])["materials"][0]
    server._write(
        "material_transcripts",
        {
            "id": material["id"],
            "project_id": project["id"],
            "material_id": material["id"],
            "spans": [{"start_ms": 0, "end_ms": 1200, "text": "这是完整的一句话。"}],
        },
    )

    with pytest.raises(ValueError, match="AI叙事规划不可用"):
        server.edit_plan_logical(project["id"], "制作口播", require_model=True)


def test_edit_create_uses_and_persists_model_semantic_selection(
    tmp_path: Path, monkeypatch
) -> None:
    """验证模型已配置时创建剪辑使用语义排序并持久化语义证据。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    first = materials / "first.mp4"
    second = materials / "second.mp4"
    first.write_bytes(b"video")
    second.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "http://unused/v1")
    monkeypatch.setenv("VIDEO_AGENT_MODEL", "fake-model")
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "OpenAICompatibleModelGateway", _FakeSemanticGateway)
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])

    edit = server.edit_create(project["id"], "语义需求")
    persisted = server._read("edits", edit["id"])

    assert edit["timeline"]["tracks"][0]["clips"][0]["source"] == str(second)
    assert edit["selection_method"] == "model_semantic"
    assert edit["fallback_reason"] is None
    assert edit["selection_evidence"][0]["candidate_id"] == "candidate-0002"
    assert edit["selection_evidence"][0]["selection_reason"] == "模型认为更符合需求"
    assert persisted["selection_evidence"] == edit["selection_evidence"]


def test_render_preview_records_success(tmp_path: Path, monkeypatch) -> None:
    """验证预览渲染成功后持久化任务和输出路径。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "render_preview", _fake_render)
    project = server.project_create("测试项目", str(tmp_path), str(tmp_path / "output"))
    edit = {
        "id": "edit_test",
        "project_id": project["id"],
        "requirement": "",
        "timeline": {
            "version": "1.0",
            "id": "timeline_test",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [],
        },
    }
    server._write(
        "edit_authorizations", {"id": edit["id"], "project_id": project["id"]}
    )
    server._write("edits", edit)

    task = server.edit_render_preview(edit["id"])
    completed = _wait_task(task["id"])

    assert task["status"] == "queued"
    assert completed["status"] == "completed"
    assert completed["result"]["output"].endswith("edit_test-preview.mp4")


def test_scan_records_invalid_media_without_failing_task(
    tmp_path: Path, monkeypatch
) -> None:
    """验证单个无效素材不会导致整个扫描任务失败。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    (tmp_path / "broken.mp4").write_bytes(b"broken")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _broken_probe)
    project = server.project_create("测试项目", str(tmp_path), str(tmp_path / "output"))

    task = server.project_scan_materials(project["id"])
    completed = _wait_task(task["id"])

    assert task["status"] == "queued"
    assert completed["result"] == {"count": 0, "failed": 1}


def test_server_registers_minimum_tools() -> None:
    """验证 MCP Server 注册首批最小闭环工具。"""
    tools = asyncio.run(server.mcp.list_tools())

    assert {tool.name for tool in tools} == {
        "project_create",
        "project_update",
        "project_analyze_finished_videos",
        "project_get_finished_video_report",
        "project_learn_style",
        "project_analyze_materials",
        "project_get_analysis_report",
        "project_get_material_analysis_status",
        "project_get_material_transcripts",
        "project_update_transcript_span",
        "project_scan_materials",
        "project_suggest_creation",
        "material_search",
        "style_get",
        "style_list",
        "style_revise",
        "edit_create",
        "edit_create_logical",
        "edit_plan_logical",
        "edit_create_from_logical_plan",
        "edit_revise",
        "edit_export_jianying",
        "edit_render_preview",
        "task_cancel",
        "task_get_status",
    }


def test_record_id_cannot_escape_data_directory(tmp_path: Path, monkeypatch) -> None:
    """验证记录 ID 不能通过路径字符越过数据目录。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))

    try:
        server.task_get_status("../secret")
    except ValueError as error:
        assert "路径字符" in str(error)
    else:
        raise AssertionError("包含路径字符的记录 ID 应被拒绝")


def test_scan_rejects_tampered_project_materials_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """验证项目记录的素材授权目录被篡改后拒绝扫描。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    project["materials_dir"] = str(outside)
    server._write("projects", project)

    try:
        server.project_scan_materials(project["id"])
    except ValueError as error:
        assert "授权信息已被篡改" in str(error)
    else:
        raise AssertionError("篡改素材授权目录后应拒绝扫描")


def test_edit_create_rejects_material_index_outside_authorized_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """验证被篡改的素材索引不能引用授权目录外文件。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    server._write(
        "materials",
        {
            "id": project["id"],
            "materials": [
                {
                    "path": str(outside),
                    "duration_ms": 3000,
                    "streams": [{"type": "video", "width": 1920, "height": 1080}],
                }
            ],
        },
    )

    try:
        server.edit_create(project["id"], "越权测试")
    except ValueError as error:
        assert "越过授权目录" in str(error)
    else:
        raise AssertionError("授权目录外素材应被拒绝")


def test_render_rejects_tampered_edit_source(tmp_path: Path, monkeypatch) -> None:
    """验证编辑记录被篡改为引用授权目录外素材后拒绝渲染。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    source = materials / "source.mp4"
    source.write_bytes(b"video")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    edit = server.edit_create(project["id"], "越权测试")
    edit["timeline"]["tracks"][0]["clips"][0]["source"] = str(outside)
    server._write("edits", edit)

    try:
        server.edit_render_preview(edit["id"])
    except ValueError as error:
        assert "越过授权目录" in str(error)
    else:
        raise AssertionError("编辑引用授权目录外素材后应拒绝渲染")


def test_render_rejects_missing_edit_source(tmp_path: Path, monkeypatch) -> None:
    """验证编辑引用的授权目录内素材被删除后拒绝渲染。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    source = materials / "source.mp4"
    source.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "测试项目", str(materials), str(tmp_path / "output")
    )
    _wait_task(server.project_scan_materials(project["id"])["id"])
    edit = server.edit_create(project["id"], "缺失素材测试")
    source.unlink()

    try:
        server.edit_render_preview(edit["id"])
    except ValueError as error:
        assert "授权路径不存在" in str(error)
    else:
        raise AssertionError("编辑引用素材不存在时应拒绝渲染")


def test_render_rejects_tampered_edit_project_binding(
    tmp_path: Path, monkeypatch
) -> None:
    """验证剪辑记录所属项目被篡改后拒绝渲染。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    first = server.project_create("项目一", str(tmp_path), str(tmp_path / "output-one"))
    second = server.project_create(
        "项目二", str(tmp_path), str(tmp_path / "output-two")
    )
    edit = {
        "id": "edit_test",
        "project_id": first["id"],
        "timeline": {
            "version": "1.0",
            "id": "timeline_test",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [],
        },
    }
    server._write("edit_authorizations", {"id": edit["id"], "project_id": first["id"]})
    edit["project_id"] = second["id"]
    server._write("edits", edit)

    try:
        server.edit_render_preview(edit["id"])
    except ValueError as error:
        assert "归属已被篡改" in str(error)
    else:
        raise AssertionError("篡改剪辑所属项目后应拒绝渲染")


def test_render_rejects_tampered_project_output_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """验证项目记录的输出授权目录被篡改后拒绝渲染。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create("测试项目", str(tmp_path), str(tmp_path / "output"))
    edit = {
        "id": "edit_test",
        "project_id": project["id"],
        "timeline": {
            "version": "1.0",
            "id": "timeline_test",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [],
        },
    }
    server._write(
        "edit_authorizations", {"id": edit["id"], "project_id": project["id"]}
    )
    server._write("edits", edit)
    project["output_dir"] = str(tmp_path / "outside")
    server._write("projects", project)

    try:
        server.edit_render_preview(edit["id"])
    except ValueError as error:
        assert "授权信息已被篡改" in str(error)
    else:
        raise AssertionError("篡改输出授权目录后应拒绝渲染")


def test_render_rejects_renderer_output_outside_authorized_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """验证渲染器返回授权输出目录外路径时任务失败。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "render_preview", _outside_render)
    project = server.project_create("测试项目", str(tmp_path), str(tmp_path / "output"))
    edit = {
        "id": "edit_test",
        "project_id": project["id"],
        "timeline": {
            "version": "1.0",
            "id": "timeline_test",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [],
        },
    }
    server._write(
        "edit_authorizations", {"id": edit["id"], "project_id": project["id"]}
    )
    server._write("edits", edit)

    task = server.edit_render_preview(edit["id"])
    failed = _wait_task(task["id"])

    assert task["status"] == "queued"
    assert failed["status"] == "failed"
    assert "越过授权目录" in failed["message"]


def test_cancel_running_render_does_not_become_completed(
    tmp_path: Path, monkeypatch
) -> None:
    """验证运行中渲染收到取消请求后不会被后台结果覆盖为完成。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    started, release = Event(), Event()

    def blocking_render(timeline, output: Path) -> Path:
        """模拟无法立即安全中断的渲染器。

        参数:
            timeline: 测试传入的统一时间线。
            output: 预览输出路径。

        返回:
            解除阻塞后的预览输出路径。
        """
        started.set()
        release.wait(timeout=5)
        return output.resolve()

    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "render_preview", blocking_render)
    project = server.project_create("测试项目", str(tmp_path), str(tmp_path / "output"))
    edit = {
        "id": "edit_cancel",
        "project_id": project["id"],
        "timeline": {
            "version": "1.0",
            "id": "timeline_cancel",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [],
        },
    }
    server._write(
        "edit_authorizations", {"id": edit["id"], "project_id": project["id"]}
    )
    server._write("edits", edit)

    task = server.edit_render_preview(edit["id"])
    assert started.wait(timeout=5)
    requested = server.task_cancel(task["id"])
    release.set()
    cancelled = _wait_task(task["id"])

    assert requested["status"] == "cancel_requested"
    assert cancelled["status"] == "cancelled"
    assert cancelled["result"] is None
