from __future__ import annotations

import importlib.util
import json
import os
import platform
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Any

from video_agent import __version__
from video_agent.environment import inspect_environment
from video_agent.security import redact


def default_data_dir() -> Path:
    """返回当前进程使用的默认业务数据目录。

    返回:
        环境变量指定的数据目录，未指定时返回用户目录下的默认目录。
    """
    return Path(os.environ.get("VIDEO_AGENT_DATA_DIR", Path.home() / ".video-agent"))


def default_config_path() -> Path:
    """返回当前进程使用的默认配置文件路径。

    返回:
        环境变量指定的配置路径，未指定时返回默认数据目录内的配置文件。
    """
    return Path(os.environ.get("VIDEO_AGENT_CONFIG", default_data_dir() / "config.json"))


def _directory_writable(data_dir: Path) -> bool:
    """检测数据目录是否可写，并清理检测过程中创建的临时文件。

    参数:
        data_dir: 待检测的数据目录。

    返回:
        数据目录可创建且可写时返回 True，否则返回 False。
    """
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".doctor-", delete=True):
            pass
    except OSError:
        return False
    return True


def _build_jianying_section() -> dict[str, object]:
    """构建剪映诊断信息，包含版本检测结果和导出策略。

    返回:
        含平台支持状态、版本信息和导出策略的剪映诊断字典。
    """
    section: dict[str, object] = {
        "platform_supported": sys.platform == "win32",
        "automation_available": importlib.util.find_spec("pywinauto") is not None,
        "direct_write_available": importlib.util.find_spec("pyJianYingDraft") is not None,
    }
    if sys.platform == "win32":
        from video_agent.adapters.jianying.version import detect_jianying_version

        version_info = detect_jianying_version()
        ver = ".".join(str(v) for v in version_info.version) if version_info.version else None
        section.update(
            {
                "version": ver,
                "detection_method": version_info.detection_method,
                "encrypted_drafts": version_info.encrypted_drafts,
                "export_strategy": "direct_write" if version_info.supports_direct_write else "import_package",
            }
        )
    else:
        section.update(
            {
                "version": None,
                "detection_method": None,
                "encrypted_drafts": None,
                "export_strategy": None,
            }
        )
    return section


def doctor_report(
    data_dir: Path | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """生成不包含原始路径和凭据的本地环境诊断报告。

    参数:
        data_dir: 待检测的 SQLite 数据目录；为空时使用默认目录。
        config_path: 待检测的配置文件；为空时使用默认配置路径。

    返回:
        已脱敏且可 JSON 序列化的环境诊断报告。
    """
    resolved_data_dir = data_dir or default_data_dir()
    resolved_config_path = config_path or default_config_path()
    environment = inspect_environment()
    dependencies = {
        dependency.name: {
            "available": dependency.available,
            "version": dependency.version,
        }
        for dependency in environment.dependencies
    }
    report = {
        "version": __version__,
        "python": {"version": sys.version.split()[0], "supported": sys.version_info >= (3, 12)},
        "platform": platform.system(),
        "dependencies": dependencies,
        "config": {"exists": resolved_config_path.is_file()},
        "sqlite_data": {
            "writable": _directory_writable(resolved_data_dir),
            "database_exists": (resolved_data_dir / "records.sqlite3").is_file(),
        },
        "jianying": _build_jianying_section(),
    }
    report["ready"] = bool(
        dependencies.get("ffmpeg", {}).get("available")
        and dependencies.get("ffprobe", {}).get("available")
        and report["sqlite_data"]["writable"]
    )
    return redact(report)


def aggregate_record_counts(data_dir: Path | None = None) -> dict[str, int]:
    """按记录类别聚合 SQLite 业务记录数量。

    参数:
        data_dir: SQLite 数据目录；为空时使用默认目录。

    返回:
        以记录类别为键、记录数量为值的聚合字典；数据库不存在时返回空字典。

    异常:
        sqlite3.Error: 数据库存在但无法读取或结构不合法时抛出。
    """
    database_path = (data_dir or default_data_dir()) / "records.sqlite3"
    if not database_path.is_file():
        return {}
    with closing(sqlite3.connect(f"file:{database_path.resolve()}?mode=ro", uri=True)) as connection:
        rows = connection.execute(
            "SELECT kind, COUNT(*) FROM records GROUP BY kind ORDER BY kind"
        ).fetchall()
    return {str(kind): int(count) for kind, count in rows}


def collect_diagnostics(
    output: Path,
    data_dir: Path | None = None,
    config_path: Path | None = None,
) -> Path:
    """生成最小化且已脱敏的 JSON 或 ZIP 诊断包。

    参数:
        output: 输出 JSON 或 ZIP 文件路径，扩展名必须为 `.json` 或 `.zip`。
        data_dir: SQLite 数据目录；为空时使用默认目录。
        config_path: 配置文件路径；为空时使用默认配置路径。

    返回:
        已生成的诊断包路径。

    异常:
        ValueError: 输出扩展名不受支持时抛出。
        OSError: 输出目录或文件无法写入时抛出。
        sqlite3.Error: 数据库存在但聚合记录数量失败时抛出。
    """
    if output.suffix.lower() not in {".json", ".zip"}:
        raise ValueError("诊断输出必须使用 .json 或 .zip 扩展名")
    payload = redact(
        {
            "doctor": doctor_report(data_dir=data_dir, config_path=config_path),
            "record_counts": aggregate_record_counts(data_dir),
        }
    )
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".json":
        output.write_text(content, encoding="utf-8")
    else:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("diagnostics.json", content)
    return output
