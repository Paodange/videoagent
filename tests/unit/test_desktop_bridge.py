from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from io import StringIO
from types import SimpleNamespace

from video_agent.desktop_bridge import DesktopBridge, serve


def _backend() -> SimpleNamespace:
    """创建记录桌面调用参数的测试后端。

    返回:
        带全部桌面协议工具函数的测试替身。
    """
    names = [
        "project_create",
        "project_scan_materials",
        "project_analyze_materials",
        "project_get_analysis_report",
        "project_get_material_analysis_status",
        "project_get_material_transcripts",
        "project_update_transcript_span",
        "project_suggest_creation",
        "task_get_status",
        "task_cancel",
        "edit_create_logical",
        "edit_plan_logical",
        "edit_create_from_logical_plan",
        "edit_revise",
        "edit_render_preview",
        "edit_export_jianying",
    ]
    values = {
        name: (lambda operation: lambda **params: {"operation": operation, **params})(
            name
        )
        for name in names
    }
    values["_safe_error_message"] = lambda error: str(error)
    values["_list_records"] = lambda kind: []
    values["_write"] = lambda kind, record: record
    values["_authorized_project"] = lambda project_id: {"id": project_id}
    return SimpleNamespace(**values)


def test_dispatch_exposes_health_and_maps_domain_method() -> None:
    """验证健康检查与项目创建请求映射到预期领域工具。"""
    bridge = DesktopBridge(_backend())

    health = bridge.dispatch("health", {})
    project = bridge.dispatch(
        "project.create",
        {"name": "演示", "materials_dir": "materials", "output_dir": "output"},
    )

    assert health["protocol_version"] == 1
    assert "edit.create_logical" in health["methods"]
    assert "project.find_by_materials" in health["methods"]
    assert "config.update" in health["methods"]
    assert "ai.complete_requirements" in health["methods"]
    assert "ai.parse_generation_requirement" in health["methods"]
    assert "ai.parse_edit_revision" in health["methods"]
    assert "project.analysis_status" in health["methods"]
    assert "project.transcripts" in health["methods"]
    assert "project.update_transcript" in health["methods"]
    assert "material_library.list" in health["methods"]
    assert "material_library.activate" in health["methods"]
    assert "material_library.relink" in health["methods"]
    assert project == {
        "operation": "project_create",
        "name": "演示",
        "materials_dir": "materials",
        "output_dir": "output",
    }


def test_dispatch_maps_redacted_model_settings(monkeypatch) -> None:
    """验证桌面协议映射模型设置读取、保存和连接测试。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    calls = []

    def get_settings() -> dict:
        """返回模拟的未配置模型状态。"""
        return {"model_ready": False}

    def update_settings(settings: dict) -> dict:
        """记录模拟的模型设置保存请求。

        参数:
            settings: 待保存的模型设置。

        返回:
            模拟的已就绪模型状态。
        """
        calls.append(("update", settings))
        return {"model_ready": True}

    def test_settings(settings: dict) -> dict:
        """记录模拟的模型连接测试请求。

        参数:
            settings: 待测试的模型设置。

        返回:
            模拟的连接成功状态。
        """
        calls.append(("test", settings))
        return {"connected": True}

    def authorize_workspace(materials_dir: str, output_dir: str) -> dict:
        """记录模拟的桌面工作区授权请求。

        参数:
            materials_dir: 用户选择的素材目录。
            output_dir: 桌面输出目录。

        返回:
            模拟的规范化授权目录。
        """
        calls.append(
            ("authorize", {"materials_dir": materials_dir, "output_dir": output_dir})
        )
        return {"materials_dir": materials_dir, "output_dir": output_dir}

    def complete_requirements(
        requirement: str, theme: str, target_duration_ms: int, narrative: str
    ) -> dict:
        """记录模拟的AI需求补全请求。

        参数:
            requirement: 用户需求。
            theme: 当前主题。
            target_duration_ms: 当前目标时长。
            narrative: 当前叙事方式。

        返回:
            模拟的结构化补全结果。
        """
        calls.append(
            (
                "complete",
                {
                    "requirement": requirement,
                    "theme": theme,
                    "target_duration_ms": target_duration_ms,
                    "narrative": narrative,
                },
            )
        )
        return {"requirement": "已补全"}

    def parse_requirement(
        requirement: str, theme: str, target_duration_ms: int, narrative: str
    ) -> dict:
        """记录模拟的AI生成需求解析请求。

        参数:
            requirement: 用户原始生成需求。
            theme: 默认主题。
            target_duration_ms: 默认目标时长。
            narrative: 默认叙事方式。

        返回:
            模拟的结构化需求解析结果。
        """
        calls.append(
            (
                "parse",
                {
                    "requirement": requirement,
                    "theme": theme,
                    "target_duration_ms": target_duration_ms,
                    "narrative": narrative,
                },
            )
        )
        return {"requirement": "已解析"}

    def parse_revision(instruction: str, clips: list[dict], current: dict) -> dict:
        """记录模拟的成片自然语言修改解析请求。

        参数:
            instruction: 用户修改指令。
            clips: 当前可信片段摘要。
            current: 当前成片设置。

        返回:
            模拟的局部修订意图。
        """
        calls.append(("parse_revision", {"instruction": instruction, "clips": clips, "current": current}))
        return {"action": "revise"}

    monkeypatch.setattr(
        "video_agent.desktop_bridge.get_desktop_model_settings",
        get_settings,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.update_desktop_model_settings",
        update_settings,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.test_desktop_model_settings",
        test_settings,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.authorize_desktop_workspace",
        authorize_workspace,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.complete_desktop_requirements",
        complete_requirements,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.parse_desktop_generation_requirement",
        parse_requirement,
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.parse_desktop_edit_revision",
        parse_revision,
    )
    bridge = DesktopBridge(_backend())

    assert bridge.dispatch("config.get", {}) == {"model_ready": False}
    assert bridge.dispatch("config.update", {"settings": {"mode": "cloud_model"}}) == {
        "model_ready": True
    }
    assert bridge.dispatch(
        "config.test_model", {"settings": {"mode": "cloud_model"}}
    ) == {"connected": True}
    assert bridge.dispatch(
        "config.authorize_workspace",
        {"materials_dir": "C:/materials", "output_dir": "C:/output"},
    ) == {"materials_dir": "C:/materials", "output_dir": "C:/output"}
    assert bridge.dispatch(
        "ai.complete_requirements",
        {
            "requirement": "招聘视频",
            "theme": "招聘",
            "target_duration_ms": 20000,
            "narrative": "故事叙述",
        },
    ) == {"requirement": "已补全"}
    assert bridge.dispatch(
        "ai.parse_generation_requirement",
        {
            "requirement": "招聘视频",
            "theme": "招聘",
            "target_duration_ms": 30000,
            "narrative": "痛点—价值",
        },
    ) == {"requirement": "已解析"}
    assert bridge.dispatch(
        "ai.parse_edit_revision",
        {
            "instruction": "删掉第二段",
            "clips": [{"clip_id": "clip-2"}],
            "current": {"requirement": "招聘视频"},
        },
    ) == {"action": "revise"}
    assert calls == [
        ("update", {"mode": "cloud_model"}),
        ("test", {"mode": "cloud_model"}),
        (
            "authorize",
            {"materials_dir": "C:/materials", "output_dir": "C:/output"},
        ),
        (
            "complete",
            {
                "requirement": "招聘视频",
                "theme": "招聘",
                "target_duration_ms": 20000,
                "narrative": "故事叙述",
            },
        ),
        (
            "parse",
            {
                "requirement": "招聘视频",
                "theme": "招聘",
                "target_duration_ms": 30000,
                "narrative": "痛点—价值",
            },
        ),
        (
            "parse_revision",
            {
                "instruction": "删掉第二段",
                "clips": [{"clip_id": "clip-2"}],
                "current": {"requirement": "招聘视频"},
            },
        ),
    ]


def test_find_project_by_materials_reuses_latest_authorized_project(tmp_path) -> None:
    """验证桌面端可按素材目录复用最近项目及其分析缓存。"""
    backend = _backend()
    backend._list_records = lambda kind: [
        {"id": "old", "materials_dir": str(tmp_path), "updated_at": "2026-01-01"},
        {"id": "new", "materials_dir": str(tmp_path), "updated_at": "2026-08-14"},
    ]
    backend._authorized_project = lambda project_id: {
        "id": project_id,
        "authorized": True,
    }

    result = DesktopBridge(backend).dispatch(
        "project.find_by_materials", {"materials_dir": str(tmp_path)}
    )

    assert result == {"project": {"id": "new", "authorized": True}}


def test_find_project_by_materials_skips_project_with_revoked_output_root(
    tmp_path,
) -> None:
    """验证同素材旧项目输出授权失效时跳过旧记录而不是阻塞新建项目。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    backend = _backend()

    def list_records(kind: str) -> list[dict]:
        """返回一个输出授权已经撤销的旧项目。

        参数:
            kind: 待读取的记录类型。

        返回:
            模拟的旧项目记录列表。
        """
        return [
            {
                "id": "revoked",
                "materials_dir": str(tmp_path),
                "updated_at": "2026-08-14",
            }
        ]

    backend._list_records = list_records

    def reject_project(project_id: str) -> dict:
        """模拟旧项目的输出根目录授权已经撤销。

        参数:
            project_id: 待校验的旧项目ID。

        异常:
            ValueError: 始终模拟项目授权失效。
        """
        raise ValueError(f"项目授权失效: {project_id}")

    backend._authorized_project = reject_project

    result = DesktopBridge(backend).dispatch(
        "project.find_by_materials", {"materials_dir": str(tmp_path)}
    )

    assert result == {"project": None}


def test_material_library_lists_historical_and_missing_videos(tmp_path) -> None:
    """验证素材库保留历史目录，并逐项标记可用、变化和丢失文件。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    available = tmp_path / "available"
    missing = tmp_path / "missing"
    available.mkdir()
    first = available / "first.mp4"
    first.write_bytes(b"first")
    changed = available / "changed.mp4"
    changed.write_bytes(b"changed")
    backend = _backend()
    backend._list_records = lambda kind: {
        "projects": [
            {
                "id": "project_available",
                "name": "可用目录",
                "materials_dir": str(available),
                "updated_at": "2026-08-17T10:00:00+00:00",
            },
            {
                "id": "project_missing",
                "name": "丢失目录",
                "materials_dir": str(missing),
                "updated_at": "2026-08-16T10:00:00+00:00",
            },
        ],
        "materials": [
            {
                "id": "project_available",
                "materials": [
                    {
                        "id": "material_first",
                        "path": str(first),
                        "relative_path": "first.mp4",
                        "mtime_ns": first.stat().st_mtime_ns,
                        "duration_ms": 1000,
                    },
                    {
                        "id": "material_changed",
                        "path": str(changed),
                        "relative_path": "changed.mp4",
                        "mtime_ns": changed.stat().st_mtime_ns - 1,
                        "duration_ms": 2000,
                    },
                ],
            },
            {
                "id": "project_missing",
                "materials": [
                    {
                        "id": "material_missing",
                        "path": str(missing / "lost.mp4"),
                        "relative_path": "lost.mp4",
                        "mtime_ns": 1,
                        "duration_ms": 3000,
                    }
                ],
            },
        ],
    }.get(kind, [])
    backend.project_get_material_analysis_status = lambda *args, **kwargs: {
        "materials": [
            {"material_id": "material_first", "status": "completed"},
            {"material_id": "material_changed", "status": "completed"},
        ]
    }

    result = DesktopBridge(backend).dispatch("material_library.list", {})

    assert result["summary"] == {"folders": 2, "videos": 3, "missing": 1}
    assert [item["availability"] for item in result["folders"][0]["videos"]] == [
        "available",
        "changed",
    ]
    assert result["folders"][1]["availability"] == "missing"
    assert result["folders"][1]["videos"][0]["status"] == "missing"


def test_material_library_relinks_project_and_index(tmp_path, monkeypatch) -> None:
    """验证重新定位目录会同步项目授权与历史素材绝对路径。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    target = tmp_path / "target"
    target.mkdir()
    output = tmp_path / "output"
    writes: list[tuple[str, dict]] = []
    backend = _backend()
    records = {
        "projects": [{"id": "project_1", "materials_dir": str(tmp_path / "old")}],
        "materials": [
            {
                "id": "project_1",
                "materials": [
                    {
                        "id": "material_1",
                        "relative_path": "nested/video.mp4",
                        "path": str(tmp_path / "old" / "nested" / "video.mp4"),
                    }
                ],
            }
        ],
    }
    backend._list_records = lambda kind: records.get(kind, [])
    backend._write = lambda kind, record: writes.append((kind, record.copy())) or record
    backend._authorized_project = lambda project_id: next(
        item for kind, item in writes if kind == "projects" and item["id"] == project_id
    )
    monkeypatch.setattr(
        "video_agent.desktop_bridge.authorize_desktop_workspace",
        lambda materials_dir, output_dir: {
            "materials_dir": materials_dir,
            "output_dir": output_dir,
        },
    )

    result = DesktopBridge(backend).dispatch(
        "material_library.relink",
        {
            "project_id": "project_1",
            "materials_dir": str(target),
            "output_dir": str(output),
        },
    )

    assert result["materials_dir"] == str(target.resolve())
    material_write = next(item for kind, item in writes if kind == "materials")
    assert material_write["materials"][0]["path"] == str(
        target.resolve() / "nested" / "video.mp4"
    )


def test_handle_request_returns_structured_error() -> None:
    """验证未知方法和非法请求不会中断服务，并返回结构化错误。"""
    bridge = DesktopBridge(_backend())

    response = bridge.handle_request(
        {"id": "request-1", "method": "unknown", "params": {}}
    )
    invalid = bridge.handle_request([])

    assert response["ok"] is False
    assert response["error"]["type"] == "ValueError"
    assert invalid == {
        "id": None,
        "ok": False,
        "error": {"type": "ValueError", "message": "桌面请求必须是JSON对象"},
    }


def test_serve_streams_agent_events_before_final_response() -> None:
    """验证桌面JSON行协议会在最终结果前写出同请求的Agent增量事件。"""
    backend = _backend()
    active_callback = None

    @contextmanager
    def progress_scope(callback):
        """安装测试调用使用的临时进度函数。

        参数:
            callback: 桌面桥接提供的事件写出函数。

        返回:
            退出时清理临时进度函数的上下文管理器。
        """
        nonlocal active_callback
        active_callback = callback
        try:
            yield
        finally:
            active_callback = None

    def plan_logical(**params) -> dict:
        """发送一条进度并返回模拟叙事结果。

        参数:
            params: 桌面协议传入的叙事规划参数。

        返回:
            包含输入参数的模拟结果。
        """
        assert active_callback is not None
        active_callback(
            {"phase": "narrative", "title": "正在生成", "detail": "已接收24个字符"}
        )
        return {"id": "plan-1", **params}

    backend.agent_progress_scope = progress_scope
    backend.edit_plan_logical = plan_logical
    bridge = DesktopBridge(backend)
    bridge._handlers["edit.plan_logical"] = plan_logical
    output = StringIO()
    serve(
        StringIO(
            '{"id":"stream-1","method":"edit.plan_logical","params":{"project_id":"p","requirement":"r"},"stream":true}\n'
        ),
        output,
        bridge,
    )

    messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert messages[0]["event"]["phase"] == "narrative"
    assert messages[1]["ok"] is True
    assert messages[1]["result"]["id"] == "plan-1"


def test_serve_handles_multiple_lines_and_invalid_json() -> None:
    """验证JSON行服务持续响应多条请求并隔离单条解析失败。"""
    input_stream = StringIO('{"id":"1","method":"health","params":{}}\nnot-json\n')
    output_stream = StringIO()

    serve(input_stream, output_stream, DesktopBridge(_backend()))

    responses = [json.loads(line) for line in output_stream.getvalue().splitlines()]
    assert responses[0]["id"] == "1"
    assert responses[0]["ok"] is True
    assert responses[1] == {
        "id": None,
        "ok": False,
        "error": {"type": "JSONDecodeError", "message": "桌面请求不是有效JSON"},
    }


def test_jianying_import_runs_in_background_and_reports_status(tmp_path) -> None:
    """验证剪映UI自动化在后台执行且协议可持续查询最终状态。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    release = threading.Event()

    def runner(package_path, project_name, *, reset=False):
        """模拟等待确认后的剪映导入执行器。

        参数:
            package_path: 测试导入包目录。
            project_name: 测试目标草稿名称。
            reset: 是否重置既有任务状态。

        返回:
            模拟的剪映任务结果。
        """
        release.wait(timeout=2)
        return {
            "package": str(package_path),
            "project_name": project_name,
            "reset": reset,
        }

    bridge = DesktopBridge(_backend(), jianying_runner=runner)
    started = bridge.dispatch(
        "jianying.import.start",
        {
            "package_path": str(tmp_path / "package"),
            "project_name": "目标草稿",
            "reset": True,
        },
    )

    assert started["status"] in {"queued", "running"}
    release.set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        status = bridge.dispatch("jianying.import.status", {"job_id": started["id"]})
        if status["status"] == "completed":
            break
        time.sleep(0.01)

    assert status["status"] == "completed"
    assert status["result"]["project_name"] == "目标草稿"
    assert status["result"]["reset"] is True


def test_jianying_import_reports_safe_failure(tmp_path) -> None:
    """验证剪映UI自动化异常被隔离为可查询的失败状态。

    参数:
        tmp_path: pytest 提供的临时目录。
    """

    def runner(package_path, project_name, *, reset=False):
        """模拟失败的剪映导入执行器。

        参数:
            package_path: 测试导入包目录。
            project_name: 测试目标草稿名称。
            reset: 是否重置既有任务状态。

        异常:
            RuntimeError: 始终模拟自动化失败。
        """
        raise RuntimeError(f"无法导入 {project_name}")

    bridge = DesktopBridge(_backend(), jianying_runner=runner)
    started = bridge.dispatch(
        "jianying.import.start",
        {"package_path": str(tmp_path / "package"), "project_name": "失败草稿"},
    )
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        status = bridge.dispatch("jianying.import.status", {"job_id": started["id"]})
        if status["status"] == "failed":
            break
        time.sleep(0.01)

    assert status["status"] == "failed"
    assert status["message"] == "无法导入 失败草稿"
