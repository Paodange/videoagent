from __future__ import annotations

from pathlib import Path

from video_agent.adapters.jianying import prepare_import_package
from video_agent.timeline import Timeline


def _validate_project_name(project_name: str) -> str:
    """校验并规范化用户确认的剪映目标草稿名称。

    参数:
        project_name: 用户准备导入内容的剪映目标草稿名称。

    返回:
        去除首尾空白后的目标草稿名称。

    异常:
        ValueError: 草稿名称为空或包含路径字符时抛出。
    """
    name = project_name.strip()
    if not name or name in {".", ".."} or "/" in name or "\\" in name or Path(name).name != name:
        raise ValueError("目标剪映草稿名不能为空或包含路径字符")
    return name


def edit_export_jianying(edit_id: str, project_name: str) -> dict:
    """为已授权剪辑生成剪映导入包，不执行高风险 UI 自动化。

    参数:
        edit_id: 待生成剪映导入包的剪辑 ID。
        project_name: 用户准备导入内容的目标剪映草稿名称。

    返回:
        已完成或失败的任务记录；成功结果包含导入包路径、后续 CLI 参数和确认信息。

    异常:
        ValueError: 剪辑归属、素材引用或项目目录授权被篡改时抛出。
        OSError: 项目、剪辑或任务记录无法读写时抛出。
    """
    # 延迟导入服务层，避免 server 注册本工具时产生模块循环依赖。
    from video_agent.mcp import server

    edit, project = server._authorized_edit(edit_id)
    task = server._new_task("export_jianying", edit["project_id"], edit_id)
    output_dir = Path(project["output_dir"])
    package = server._require_within(output_dir / f"{edit_id}-jianying", output_dir)
    try:
        name = _validate_project_name(project_name)
        prepared = prepare_import_package(Timeline.model_validate(edit["timeline"]), package)
        prepared = server._require_within(Path(prepared), output_dir, must_exist=True)
        result = {
            "package": str(prepared),
            "project_name": name,
            "next_cli_args": [
                "uv",
                "run",
                "video-agent",
                "run-jianying-task",
                str(prepared),
                name,
            ],
            "confirmation_required": True,
            "confirmation": (
                f"请先打开并确认目标剪映草稿“{name}”。后续 CLI 会清空该草稿当前时间线，"
                "MCP 工具不会自动执行此操作。"
            ),
        }
        return server._finish_task(task, "completed", "剪映导入包生成完成，等待用户确认", result)
    except Exception as error:
        return server._finish_task(task, "failed", str(error))
