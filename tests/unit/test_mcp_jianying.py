from __future__ import annotations

import asyncio
from pathlib import Path

from video_agent.mcp import jianying_tools, server


def _create_edit(tmp_path: Path, monkeypatch) -> tuple[dict, dict]:
    """创建通过授权校验的测试项目和剪辑。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。

    返回:
        测试项目记录和剪辑记录。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    source = materials / "source.mp4"
    source.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create("测试项目", str(materials), str(tmp_path / "output"))
    edit = {
        "id": "edit_test",
        "project_id": project["id"],
        "timeline": {
            "version": "1.0",
            "id": "timeline_test",
            "canvas": {"width": 1920, "height": 1080, "fps": 30},
            "tracks": [
                {
                    "id": "video-main",
                    "type": "video",
                    "clips": [
                        {
                            "id": "clip-1",
                            "source": str(source),
                            "timeline_start_ms": 0,
                            "duration_ms": 1000,
                        }
                    ],
                }
            ],
        },
    }
    server._write("edit_authorizations", {"id": edit["id"], "project_id": project["id"]})
    server._write("edits", edit)
    return project, edit


def _fake_prepare(timeline, output: Path) -> Path:
    """模拟成功生成剪映导入包。

    参数:
        timeline: 测试传入的统一时间线。
        output: 待创建的导入包目录。

    返回:
        已创建的导入包目录。
    """
    output.mkdir()
    return output


def test_export_jianying_creates_safe_package_task(tmp_path: Path, monkeypatch) -> None:
    """验证工具只生成授权目录内导入包和待确认 CLI 参数。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, edit = _create_edit(tmp_path, monkeypatch)
    monkeypatch.setattr(jianying_tools, "prepare_import_package", _fake_prepare)

    task = jianying_tools.edit_export_jianying(edit["id"], "目标草稿")

    package = Path(task["result"]["package"])
    assert task["status"] == "completed"
    assert package.parent == Path(project["output_dir"])
    assert task["result"]["confirmation_required"] is True
    assert task["result"]["next_cli_args"][-2:] == [str(package), "目标草稿"]
    assert server.task_get_status(task["id"]) == task


def test_export_jianying_rejects_invalid_project_names_and_records_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """验证空白或包含路径字符的目标草稿名会明确失败并持久化。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _, edit = _create_edit(tmp_path, monkeypatch)

    for project_name in (" ", "../错误草稿"):
        task = jianying_tools.edit_export_jianying(edit["id"], project_name)
        assert task["status"] == "failed"
        assert "不能为空或包含路径字符" in task["message"]
        assert server.task_get_status(task["id"]) == task


def test_export_jianying_existing_package_fails_without_overwrite(tmp_path: Path, monkeypatch) -> None:
    """验证已有导入包被明确拒绝且内容不被覆盖。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, edit = _create_edit(tmp_path, monkeypatch)
    package = Path(project["output_dir"]) / f"{edit['id']}-jianying"
    package.mkdir()
    marker = package / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    task = jianying_tools.edit_export_jianying(edit["id"], "目标草稿")

    assert task["status"] == "failed"
    assert "已存在" in task["message"]
    assert marker.read_text(encoding="utf-8") == "keep"


def test_export_jianying_rejects_tampered_edit_before_task(tmp_path: Path, monkeypatch) -> None:
    """验证越权剪辑在生成任务和导入包前被拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _, edit = _create_edit(tmp_path, monkeypatch)
    edit["timeline"]["tracks"][0]["clips"][0]["source"] = str(tmp_path / "outside.mp4")
    (tmp_path / "outside.mp4").write_bytes(b"video")
    server._write("edits", edit)

    try:
        jianying_tools.edit_export_jianying(edit["id"], "目标草稿")
    except ValueError as error:
        assert "越过授权目录" in str(error)
    else:
        raise AssertionError("越权剪辑应在创建任务前被拒绝")


def test_server_registers_jianying_export_tool() -> None:
    """验证 MCP Server 注册安全剪映导出工具。"""
    tools = asyncio.run(server.mcp.list_tools())

    assert "edit_export_jianying" in {tool.name for tool in tools}
