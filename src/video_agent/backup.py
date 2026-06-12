from __future__ import annotations

import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from video_agent import __version__
from video_agent.diagnostics import default_data_dir

_MANIFEST_NAME = "manifest.json"
_DATABASE_NAME = "records.sqlite3"
_ALLOWED_MEMBERS = {_MANIFEST_NAME, _DATABASE_NAME}


class BackupError(ValueError):
    """表示备份归档或恢复输入不满足安全与完整性要求。"""


def _backup_database(source: Path, destination: Path) -> None:
    """使用 SQLite 在线备份 API 创建一致性数据库快照。

    参数:
        source: 源 SQLite 数据库路径。
        destination: 快照输出路径。

    异常:
        sqlite3.Error: 源数据库无法读取或快照无法写入时抛出。
    """
    with closing(sqlite3.connect(source)) as source_connection:
        with closing(sqlite3.connect(destination)) as destination_connection:
            source_connection.backup(destination_connection)


def _manifest() -> dict[str, Any]:
    """创建不包含环境变量和本地路径的备份清单。

    返回:
        可 JSON 序列化的备份清单。
    """
    return {
        "format": "video-agent-sqlite-backup",
        "format_version": 1,
        "app_version": __version__,
        "created_at": datetime.now(UTC).isoformat(),
        "database": _DATABASE_NAME,
    }


def create_backup(output: Path, data_dir: Path | None = None) -> Path:
    """创建仅包含一致性 SQLite 快照与清单的 ZIP 备份。

    参数:
        output: ZIP 备份输出路径。
        data_dir: SQLite 数据目录；为空时使用默认目录。

    返回:
        已生成的备份归档路径。

    异常:
        FileNotFoundError: 当前 SQLite 数据库不存在时抛出。
        ValueError: 输出文件不是 `.zip` 时抛出。
        OSError: 输出归档无法写入时抛出。
        sqlite3.Error: SQLite 一致性备份失败时抛出。
    """
    if output.suffix.lower() != ".zip":
        raise ValueError("备份输出必须使用 .zip 扩展名")
    database_path = (data_dir or default_data_dir()) / _DATABASE_NAME
    if not database_path.is_file():
        raise FileNotFoundError("当前 SQLite 数据库不存在")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary_dir:
        snapshot = Path(temporary_dir) / _DATABASE_NAME
        _backup_database(database_path, snapshot)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(_MANIFEST_NAME, json.dumps(_manifest(), ensure_ascii=False, indent=2))
            archive.write(snapshot, _DATABASE_NAME)
    return output


def _validate_archive(archive: zipfile.ZipFile) -> dict[str, Any]:
    """校验备份归档成员、路径和清单结构。

    参数:
        archive: 待校验的已打开 ZIP 归档。

    返回:
        校验通过的备份清单。

    异常:
        BackupError: 归档包含越权路径、额外成员或无效清单时抛出。
    """
    names = archive.namelist()
    for name in names:
        path = PurePosixPath(name.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or len(path.parts) != 1:
            raise BackupError("备份归档包含越权路径")
    if len(names) != len(set(names)) or set(names) != _ALLOWED_MEMBERS:
        raise BackupError("备份归档结构不合法")
    try:
        manifest = json.loads(archive.read(_MANIFEST_NAME))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("备份清单不合法") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != "video-agent-sqlite-backup":
        raise BackupError("备份格式不受支持")
    if manifest.get("format_version") != 1 or manifest.get("database") != _DATABASE_NAME:
        raise BackupError("备份版本或数据库成员不受支持")
    return manifest


def _validate_database(path: Path) -> None:
    """校验恢复候选数据库可读取且完整。

    参数:
        path: 待校验的 SQLite 数据库路径。

    异常:
        BackupError: 数据库损坏或缺少业务记录表时抛出。
    """
    try:
        with closing(sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'records'"
            ).fetchone()
    except sqlite3.Error as exc:
        raise BackupError("备份中的 SQLite 数据库无法读取") from exc
    if integrity != ("ok",) or table is None:
        raise BackupError("备份中的 SQLite 数据库损坏或结构不合法")


def _remove_sqlite_sidecars(database_path: Path) -> None:
    """删除待替换数据库对应的旧 WAL 与共享内存文件。

    参数:
        database_path: 即将被替换的 SQLite 主数据库路径。

    异常:
        OSError: 旁文件仍被占用或无法删除时抛出。
    """
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{database_path}{suffix}")
        if sidecar.exists():
            sidecar.unlink()


def restore_backup(input_path: Path, data_dir: Path | None = None) -> Path | None:
    """恢复 SQLite 备份，并在覆盖前备份当前数据库。

    参数:
        input_path: 待恢复的 ZIP 备份归档。
        data_dir: SQLite 数据目录；为空时使用默认目录。

    返回:
        恢复前当前数据库的备份归档路径；当前数据库不存在时返回 None。

    异常:
        BackupError: 归档结构、路径或数据库内容不合法时抛出。
        OSError: 归档无法读取或数据库无法替换时抛出。
        sqlite3.Error: 当前数据库的恢复前备份失败时抛出。
        zipfile.BadZipFile: 输入不是合法 ZIP 文件时抛出。
    """
    target_dir = data_dir or default_data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    database_path = target_dir / _DATABASE_NAME
    with tempfile.TemporaryDirectory(dir=target_dir) as temporary_dir:
        candidate = Path(temporary_dir) / _DATABASE_NAME
        with zipfile.ZipFile(input_path, "r") as archive:
            _validate_archive(archive)
            # 只读取经过严格成员校验的固定数据库成员，避免 extract 引入路径穿越。
            candidate.write_bytes(archive.read(_DATABASE_NAME))
        _validate_database(candidate)

        previous_backup = None
        if database_path.is_file():
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            previous_backup = target_dir / f"pre-restore-{timestamp}.zip"
            create_backup(previous_backup, target_dir)
        # 旧 WAL 可能包含主库快照之后的事务，必须在替换前清理。
        _remove_sqlite_sidecars(database_path)
        candidate.replace(database_path)
    return previous_backup
