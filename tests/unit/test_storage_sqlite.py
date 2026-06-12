from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import pytest

from video_agent.storage import SQLiteRecordStore
from video_agent.storage import sqlite as sqlite_storage


def _write_legacy_record(data_dir: Path, kind: str, record_id: str, record: object) -> Path:
    """写入迁移测试使用的旧目录 JSON 记录。

    参数:
        data_dir: 测试数据目录。
        kind: 旧记录类别。
        record_id: 旧记录文件名 ID。
        record: 待序列化的旧记录内容。

    返回:
        已写入的旧 JSON 文件路径。

    异常:
        OSError: 目录或文件无法创建时抛出。
        TypeError: 记录无法序列化时抛出。
    """
    directory = data_dir / kind
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{record_id}.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return path


def test_store_migrates_legacy_json_once_and_retains_backup(tmp_path: Path) -> None:
    """验证首次初始化完整迁移旧 JSON，且后续不会用备份覆盖新值。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    legacy = _write_legacy_record(tmp_path, "projects", "project_1", {"id": "project_1", "v": 1})

    store = SQLiteRecordStore(tmp_path)
    store.write("projects", {"id": "project_1", "v": 2})
    reopened = SQLiteRecordStore(tmp_path)

    assert reopened.read("projects", "project_1") == {"id": "project_1", "v": 2}
    assert json.loads(legacy.read_text(encoding="utf-8")) == {"id": "project_1", "v": 1}


def test_store_rejects_invalid_legacy_json_without_partial_migration(tmp_path: Path) -> None:
    """验证损坏旧 JSON 会明确失败，修复后可重新完整迁移。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    _write_legacy_record(tmp_path, "projects", "valid", {"id": "valid"})
    invalid = _write_legacy_record(tmp_path, "projects", "invalid", {"id": "invalid"})
    invalid.write_text("{", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        SQLiteRecordStore(tmp_path)

    invalid.write_text('{"id":"invalid"}', encoding="utf-8")
    store = SQLiteRecordStore(tmp_path)

    assert store.list_records("projects") == [{"id": "invalid"}, {"id": "valid"}]


def test_store_rejects_legacy_record_id_mismatching_filename(tmp_path: Path) -> None:
    """验证旧 JSON payload 的 ID 与文件名不一致时拒绝迁移。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    _write_legacy_record(tmp_path, "projects", "project_1", {"id": "project_2"})

    with pytest.raises(ValueError, match="ID 与文件名不一致"):
        SQLiteRecordStore(tmp_path)

    _write_legacy_record(tmp_path, "projects", "project_1", {"id": "project_1"})

    assert SQLiteRecordStore(tmp_path).list_records("projects") == [{"id": "project_1"}]


def test_store_rejects_conflicting_legacy_and_database_records(tmp_path: Path) -> None:
    """验证未完成迁移时旧 JSON 与数据库冲突会明确失败。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    _write_legacy_record(tmp_path, "projects", "project_1", {"id": "project_1", "v": "legacy"})
    database = tmp_path / "records.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE records(kind TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, "
            "PRIMARY KEY(kind, id))"
        )
        connection.execute(
            "INSERT INTO records(kind, id, payload) VALUES (?, ?, ?)",
            ("projects", "project_1", '{"id":"project_1","v":"database"}'),
        )

    with pytest.raises(ValueError, match="冲突"):
        SQLiteRecordStore(tmp_path)


def test_store_retries_locked_wal_initialization_deterministically(
    tmp_path: Path, monkeypatch
) -> None:
    """验证首次初始化遇到 WAL 锁竞争时会稳定等待并完成。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    original_connect = sqlite_storage.sqlite3.connect
    attempts = 0
    attempts_lock = Lock()

    class LockedOnceConnection:
        """模拟首次 WAL 配置被并发连接锁住的数据库连接。"""

        def __init__(self, connection: sqlite3.Connection) -> None:
            """保存实际 SQLite 连接。

            参数:
                connection: 被代理的实际 SQLite 连接。
            """
            self.connection = connection

        def execute(self, sql: str, parameters=()):
            """执行 SQL，并让首次 WAL 配置稳定抛出锁错误。

            参数:
                sql: 待执行 SQL。
                parameters: SQL 参数序列。

            返回:
                实际 SQLite 执行结果。

            异常:
                sqlite3.OperationalError: 首次 WAL 配置时模拟抛出。
            """
            nonlocal attempts
            if sql == "PRAGMA journal_mode = WAL":
                with attempts_lock:
                    attempts += 1
                    if attempts == 1:
                        raise sqlite3.OperationalError("database is locked")
            return self.connection.execute(sql, parameters)

        def __enter__(self):
            """进入实际连接事务上下文。

            返回:
                当前代理连接。
            """
            self.connection.__enter__()
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            """退出实际连接事务上下文。

            参数:
                exc_type: 异常类型；无异常时为空。
                exc_value: 异常实例；无异常时为空。
                traceback: 异常回溯；无异常时为空。

            返回:
                实际连接的异常处理结果。
            """
            return self.connection.__exit__(exc_type, exc_value, traceback)

        def close(self) -> None:
            """关闭实际 SQLite 连接。"""
            self.connection.close()

    def locked_once_connect(*args, **kwargs) -> LockedOnceConnection:
        """创建首次 WAL 配置被锁定的代理连接。

        参数:
            args: 传递给 sqlite3.connect 的位置参数。
            kwargs: 传递给 sqlite3.connect 的关键字参数。

        返回:
            包装实际连接的代理连接。
        """
        return LockedOnceConnection(original_connect(*args, **kwargs))

    monkeypatch.setattr(sqlite_storage.sqlite3, "connect", locked_once_connect)

    SQLiteRecordStore(tmp_path)

    assert attempts >= 2


def test_store_supports_high_concurrency_first_initialization(tmp_path: Path) -> None:
    """验证同一空目录的高并发首次初始化全部成功。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    with ThreadPoolExecutor(max_workers=16) as executor:
        stores = list(executor.map(lambda _: SQLiteRecordStore(tmp_path), range(64)))

    assert len(stores) == 64
    assert SQLiteRecordStore(tmp_path).list_records("projects") == []


def test_store_concurrent_writes_are_complete_and_recover_after_reopen(tmp_path: Path) -> None:
    """验证并发写入不会丢记录，重新打开数据库后仍可恢复。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    SQLiteRecordStore(tmp_path)

    def write_record(index: int) -> dict:
        """通过独立存储实例写入一条并发测试记录。

        参数:
            index: 用于生成记录 ID 和内容的序号。

        返回:
            已写入记录。
        """
        return SQLiteRecordStore(tmp_path).write(
            "tasks", {"id": f"task_{index:03}", "index": index}
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(write_record, range(40)))

    records = SQLiteRecordStore(tmp_path).list_records("tasks")

    assert len(records) == 40
    assert records[0] == {"id": "task_000", "index": 0}
    assert records[-1] == {"id": "task_039", "index": 39}


def test_store_failed_write_preserves_previous_record(tmp_path: Path) -> None:
    """验证无法序列化的新值不会破坏已提交记录。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    store = SQLiteRecordStore(tmp_path)
    original = {"id": "project_1", "value": "stable"}
    store.write("projects", original)

    with pytest.raises(TypeError):
        store.write("projects", {"id": "project_1", "value": object()})

    assert SQLiteRecordStore(tmp_path).read("projects", "project_1") == original


def test_store_deletes_single_record_idempotently(tmp_path: Path) -> None:
    """验证存储可幂等删除单条记录。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    store = SQLiteRecordStore(tmp_path)
    store.write("projects", {"id": "project_1"})

    assert store.delete("projects", "project_1")
    assert not store.delete("projects", "project_1")
    assert store.list_records("projects") == []
