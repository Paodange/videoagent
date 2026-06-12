from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from video_agent.backup import BackupError, create_backup, restore_backup
from video_agent.storage import SQLiteRecordStore


def test_backup_and_restore_database_with_pre_restore_backup(tmp_path: Path) -> None:
    """验证一致性备份可恢复记录且恢复前保存当前数据库。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    data_dir = tmp_path / "data"
    store = SQLiteRecordStore(data_dir)
    store.write("projects", {"id": "project_1", "value": "backup"})
    archive = create_backup(tmp_path / "backup.zip", data_dir)
    store.write("projects", {"id": "project_1", "value": "current"})

    previous = restore_backup(archive, data_dir)

    assert previous is not None and previous.is_file()
    assert SQLiteRecordStore(data_dir).read("projects", "project_1")["value"] == "backup"

    current_copy_dir = tmp_path / "current-copy"
    restore_backup(previous, current_copy_dir)
    assert SQLiteRecordStore(current_copy_dir).read("projects", "project_1")["value"] == "current"


def test_backup_archive_does_not_include_environment_api_keys(tmp_path: Path, monkeypatch) -> None:
    """验证备份归档不会包含环境 API key。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "data"
    SQLiteRecordStore(data_dir)
    monkeypatch.setenv("VIDEO_AGENT_MODEL_API_KEY", "sk-never-back-up-this")

    archive = create_backup(tmp_path / "backup.zip", data_dir)

    assert b"sk-never-back-up-this" not in archive.read_bytes()
    with zipfile.ZipFile(archive) as opened:
        assert set(opened.namelist()) == {"manifest.json", "records.sqlite3"}


@pytest.mark.parametrize("member", ["../records.sqlite3", r"..\records.sqlite3", "/records.sqlite3"])
def test_restore_rejects_malicious_archive_paths(tmp_path: Path, member: str) -> None:
    """验证恢复拒绝包含路径穿越或绝对路径的恶意归档。

    参数:
        tmp_path: pytest 提供的临时目录。
        member: 待写入归档的恶意成员路径。
    """
    archive = tmp_path / "malicious.zip"
    with zipfile.ZipFile(archive, "w") as opened:
        opened.writestr("manifest.json", '{"format":"video-agent-sqlite-backup"}')
        opened.writestr(member, b"malicious")

    with pytest.raises(BackupError, match="越权路径"):
        restore_backup(archive, tmp_path / "data")


def test_restore_rejects_extra_archive_members(tmp_path: Path) -> None:
    """验证恢复拒绝包含未授权额外文件的归档。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    archive = tmp_path / "extra.zip"
    with zipfile.ZipFile(archive, "w") as opened:
        opened.writestr("manifest.json", '{"format":"video-agent-sqlite-backup"}')
        opened.writestr("records.sqlite3", b"not sqlite")
        opened.writestr("api-key.txt", "secret")

    with pytest.raises(BackupError, match="结构不合法"):
        restore_backup(archive, tmp_path / "data")


def test_restore_rejects_invalid_sqlite_without_replacing_current_database(tmp_path: Path) -> None:
    """验证损坏数据库被拒绝且当前数据库保持不变。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    data_dir = tmp_path / "data"
    SQLiteRecordStore(data_dir).write("projects", {"id": "stable"})
    archive = tmp_path / "invalid.zip"
    with zipfile.ZipFile(archive, "w") as opened:
        opened.writestr(
            "manifest.json",
            '{"format":"video-agent-sqlite-backup","format_version":1,'
            '"database":"records.sqlite3"}',
        )
        opened.writestr("records.sqlite3", b"not sqlite")

    with pytest.raises(BackupError, match="无法读取"):
        restore_backup(archive, data_dir)

    assert SQLiteRecordStore(data_dir).read("projects", "stable") == {"id": "stable"}
