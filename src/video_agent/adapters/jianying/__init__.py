from video_agent.adapters.jianying.capcut_cli import CapCutCliAdapter, JianyingExportError
from video_agent.adapters.jianying.direct_draft import DirectDraftError, DirectDraftWriter
from video_agent.adapters.jianying.import_package import ImportPackageError, prepare_import_package
from video_agent.adapters.jianying.task import JianyingTaskError, get_jianying_task_state, run_jianying_import_task
from video_agent.adapters.jianying.ui_automation import (
    JianyingAutomationError,
    add_jianying_subtitle_to_timeline,
    assemble_jianying_timeline,
    import_jianying_media,
    import_jianying_subtitle,
    inspect_jianying_windows,
    open_jianying_project,
)
from video_agent.adapters.jianying.version import JianyingVersionInfo, detect_jianying_version


def create_jianying_exporter(
    version_info: JianyingVersionInfo,
) -> DirectDraftWriter | None:
    """根据版本信息返回合适的剪映导出器。

    参数:
        version_info: detect_jianying_version() 返回的版本检测结果。

    返回:
        supports_direct_write 为 True 时返回 DirectDraftWriter，否则返回 None（走 UI 自动化路径）。
    """
    if version_info.supports_direct_write:
        return DirectDraftWriter()
    return None


__all__ = [
    "CapCutCliAdapter",
    "add_jianying_subtitle_to_timeline",
    "assemble_jianying_timeline",
    "create_jianying_exporter",
    "detect_jianying_version",
    "DirectDraftError",
    "DirectDraftWriter",
    "ImportPackageError",
    "JianyingAutomationError",
    "JianyingExportError",
    "JianyingTaskError",
    "JianyingVersionInfo",
    "get_jianying_task_state",
    "inspect_jianying_windows",
    "import_jianying_media",
    "import_jianying_subtitle",
    "open_jianying_project",
    "prepare_import_package",
    "run_jianying_import_task",
]
