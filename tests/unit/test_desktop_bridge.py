from __future__ import annotations

import json
import threading
import time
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
    assert "project.analysis_status" in health["methods"]
    assert "project.transcripts" in health["methods"]
    assert "project.update_transcript" in health["methods"]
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
