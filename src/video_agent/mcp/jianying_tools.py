from __future__ import annotations

from pathlib import Path

from video_agent.adapters.jianying import create_jianying_exporter, prepare_import_package
from video_agent.adapters.jianying.version import JianyingVersionInfo, detect_jianying_version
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


def _version_str(version_info: JianyingVersionInfo) -> str | None:
    """将版本元组格式化为字符串，无版本时返回 None。

    参数:
        version_info: 版本检测结果。

    返回:
        "major.minor.patch" 格式字符串或 None。
    """
    if version_info.version is None:
        return None
    return ".".join(str(v) for v in version_info.version)


def edit_export_jianying(
    edit_id: str, project_name: str, force_ui_automation: bool = False
) -> dict:
    """为已授权剪辑生成剪映导出结果，根据检测到的版本自动选择直写或导入包策略。

    参数:
        edit_id: 待导出的剪辑 ID。
        project_name: 用户准备导入内容的目标剪映草稿名称。
        force_ui_automation: 是否忽略旧版草稿直写能力并始终生成UI自动化导入包。

    返回:
        包含导出策略、路径、版本和确认信息的任务记录。

    异常:
        ValueError: 剪辑归属、素材引用或项目目录授权被篡改时抛出。
        OSError: 项目、剪辑或任务记录无法读写时抛出。
    """
    from video_agent.mcp import server

    edit, project = server._authorized_edit(edit_id)
    task = server._new_task("export_jianying", edit["project_id"], edit_id)
    output_dir = Path(project["output_dir"])
    try:
        name = _validate_project_name(project_name)
        version_info = detect_jianying_version()
        exporter = create_jianying_exporter(version_info)
        timeline = Timeline.model_validate(edit["timeline"])
        ver_str = _version_str(version_info)

        if exporter is not None and not force_ui_automation:
            draft_path = exporter.write(timeline, name)
            result = {
                "strategy": "direct_write",
                "draft_path": str(draft_path),
                "project_name": name,
                "jianying_version": ver_str,
                "confirmation_required": False,
            }
        else:
            package = server._require_within(output_dir / f"{edit_id}-jianying", output_dir)
            prepared = prepare_import_package(timeline, package)
            prepared = server._require_within(Path(prepared), output_dir, must_exist=True)
            result = {
                "strategy": "import_package",
                "package": str(prepared),
                "project_name": name,
                "jianying_version": ver_str,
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
        return server._finish_task(task, "completed", "剪映导出完成", result)
    except Exception as error:
        return server._finish_task(task, "failed", str(error))
