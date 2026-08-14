from __future__ import annotations

import json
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
        "task_get_status",
        "task_cancel",
        "edit_create_logical",
        "edit_revise",
        "edit_render_preview",
        "edit_export_jianying",
    ]
    values = {
        name: (lambda operation: lambda **params: {"operation": operation, **params})(name)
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
    assert project == {
        "operation": "project_create",
        "name": "演示",
        "materials_dir": "materials",
        "output_dir": "output",
    }


def test_find_project_by_materials_reuses_latest_authorized_project(tmp_path) -> None:
    """验证桌面端可按素材目录复用最近项目及其分析缓存。"""
    backend = _backend()
    backend._list_records = lambda kind: [
        {"id": "old", "materials_dir": str(tmp_path), "updated_at": "2026-01-01"},
        {"id": "new", "materials_dir": str(tmp_path), "updated_at": "2026-08-14"},
    ]
    backend._authorized_project = lambda project_id: {"id": project_id, "authorized": True}

    result = DesktopBridge(backend).dispatch(
        "project.find_by_materials", {"materials_dir": str(tmp_path)}
    )

    assert result == {"project": {"id": "new", "authorized": True}}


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
    input_stream = StringIO(
        '{"id":"1","method":"health","params":{}}\nnot-json\n'
    )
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
