from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class DesktopConfig(BaseModel):
    """描述 SuperAgent 桌面安装版的用户配置。"""

    model_config = ConfigDict(extra="forbid")

    materials_dir: Path
    output_dir: Path
    finished_videos_dir: Path | None = None
    mode: str = "offline"
    provider: str = "none"
    model_base_url: str | None = None
    model_api_key: str | None = None
    model: str | None = None
    vision_base_url: str | None = None
    vision_api_key: str | None = None
    vision_model: str | None = None
    allow_remote_visual_analysis: bool = False
    whisper_model: str | None = None
    require_ai_narrative: bool = False
    configured: bool = True


def app_data_dir() -> Path:
    """返回 SuperAgent 当前用户数据目录。

    返回:
        `%LOCALAPPDATA%\\SuperAgent`；环境变量缺失时回退到用户目录。
    """
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "SuperAgent" if local else Path.home() / ".superagent"


def desktop_config_path() -> Path:
    """返回桌面安装版配置文件路径。

    返回:
        当前用户 SuperAgent 数据目录内的配置文件路径。
    """
    return app_data_dir() / "config.json"


def trial_config_path() -> Path:
    """返回桌面安装版试用权限配置路径。

    返回:
        当前用户 SuperAgent 数据目录内的试用权限配置路径。
    """
    return app_data_dir() / "trial.json"


def load_desktop_config(path: Path | None = None) -> DesktopConfig | None:
    """加载桌面安装版配置。

    参数:
        path: 可选配置文件路径；为空时使用默认路径。

    返回:
        配置存在时返回严格校验结果，否则返回空值。

    异常:
        OSError: 配置文件无法读取时抛出。
        pydantic.ValidationError: 配置内容不合法时抛出。
    """
    target = path or desktop_config_path()
    if not target.is_file():
        return None
    return DesktopConfig.model_validate_json(target.read_text(encoding="utf-8"))


def save_desktop_config(config: DesktopConfig, path: Path | None = None) -> Path:
    """保存桌面配置并生成最小权限配置。

    参数:
        config: 待保存的桌面安装版配置。
        path: 可选配置文件路径；为空时使用默认路径。

    返回:
        已写入的桌面配置文件路径。

    异常:
        OSError: 目录或配置文件无法创建时抛出。
    """
    materials = config.materials_dir.expanduser().resolve()
    output = config.output_dir.expanduser().resolve()
    finished = (
        config.finished_videos_dir.expanduser().resolve()
        if config.finished_videos_dir is not None
        else None
    )
    materials.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    if finished is not None and not finished.is_dir():
        raise OSError(f"历史成片文件夹不存在或无法访问: {finished}")
    normalized = config.model_copy(
        update={
            "materials_dir": materials,
            "output_dir": output,
            "finished_videos_dir": finished,
        }
    )
    target = path or desktop_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(normalized.model_dump_json(indent=2), encoding="utf-8")
    try:
        target.chmod(0o600)
    except OSError:
        pass
    trial = {
        "mode": normalized.mode,
        "allowed_material_roots": [
            str(root) for root in (materials, finished) if root is not None
        ],
        "allowed_output_roots": [str(output)],
        "allow_cloud_model": normalized.mode == "cloud_model",
        "allow_remote_visual_analysis": normalized.allow_remote_visual_analysis,
        "diagnostics_screenshots": False,
        "telemetry": False,
        "log_retention_days": 14,
        "log_max_size_bytes": 10 * 1024 * 1024,
    }
    trial_target = trial_config_path()
    trial_target.write_text(json.dumps(trial, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def apply_desktop_environment(config: DesktopConfig | None = None) -> DesktopConfig | None:
    """将桌面配置映射为现有服务使用的环境变量。

    参数:
        config: 可选已加载配置；为空时尝试读取默认配置。

    返回:
        已应用的桌面配置；未配置时返回空值。
    """
    loaded = config or load_desktop_config()
    if loaded is None:
        return None
    values = {
        "VIDEO_AGENT_DATA_DIR": str(app_data_dir() / "data"),
        "VIDEO_AGENT_CONFIG": str(desktop_config_path()),
        "VIDEO_AGENT_TRIAL_CONFIG": str(trial_config_path()),
        "VIDEO_AGENT_MODEL_BASE_URL": loaded.model_base_url,
        "VIDEO_AGENT_MODEL_API_KEY": loaded.model_api_key,
        "VIDEO_AGENT_MODEL": loaded.model,
        "VIDEO_AGENT_VISION_BASE_URL": loaded.vision_base_url,
        "VIDEO_AGENT_VISION_API_KEY": loaded.vision_api_key,
        "VIDEO_AGENT_VISION_MODEL": loaded.vision_model,
        "VIDEO_AGENT_WHISPER_MODEL": resolve_whisper_model(loaded.whisper_model),
        "VIDEO_AGENT_REQUIRE_AI_NARRATIVE": (
            "1" if loaded.require_ai_narrative else None
        ),
    }
    for name, value in values.items():
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)
    return loaded


def executable_dir() -> Path:
    """返回当前打包程序或源码运行时的可执行目录。

    返回:
        PyInstaller 打包目录；源码运行时返回当前 Python 可执行文件目录。
    """
    return Path(sys.executable).resolve().parent


def resolve_executable(name: str) -> str | None:
    """优先解析安装包内置工具，再回退系统 PATH。

    参数:
        name: 外部工具名称，例如 `ffmpeg` 或 `ffprobe`。

    返回:
        可执行文件路径；不可用时返回空值。
    """
    filename = f"{name}.exe" if os.name == "nt" and not name.lower().endswith(".exe") else name
    roots = [executable_dir()]
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        roots.insert(0, Path(bundle_root))
    for root in roots:
        for relative in (Path("tools") / filename, Path(filename)):
            candidate = root / relative
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


def resolve_whisper_model(model_name: str | None) -> str | None:
    """优先解析便携包或用户目录中的离线语音模型。

    参数:
        model_name: faster-whisper 模型名称、本地目录或空值。

    返回:
        已找到的完整本地模型目录；没有内置模型时保留原模型名称；未启用时返回空值。
    """
    if not model_name:
        return None
    configured = Path(model_name).expanduser()
    if configured.is_dir() and (configured / "model.bin").is_file():
        return str(configured.resolve())
    model_folder = configured.name
    candidates = (
        executable_dir() / "models" / "whisper" / model_folder,
        app_data_dir() / "models" / "whisper" / model_folder,
    )
    for candidate in candidates:
        if (candidate / "model.bin").is_file():
            return str(candidate.resolve())
    return model_name


def packaged_mcp_executable() -> Path:
    """返回安装版 MCP 可执行文件路径。

    返回:
        与当前设置程序同目录的 `SuperAgent-MCP.exe` 路径。
    """
    return executable_dir() / "SuperAgent-MCP.exe"


def cherry_studio_config() -> dict:
    """生成 Cherry Studio 可导入的 MCP stdio 配置。

    返回:
        指向安装版 MCP 可执行文件和用户数据目录的配置字典。
    """
    return {
        "mcpServers": {
            "superagent": {
                "command": str(packaged_mcp_executable()),
                "args": [],
                "env": {"VIDEO_AGENT_DATA_DIR": str(app_data_dir() / "data")},
            }
        }
    }


def write_cherry_studio_config() -> Path:
    """写入 Cherry Studio MCP 导入配置。

    返回:
        已生成的 Cherry Studio 配置文件路径。

    异常:
        OSError: 配置目录或文件无法写入时抛出。
    """
    target = app_data_dir() / "cherry-studio-mcp.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(cherry_studio_config(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target
