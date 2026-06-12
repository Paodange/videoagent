from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep


_LOCK_TIMEOUT_SECONDS = 30
_LOCK_RETRY_INTERVAL_SECONDS = 0.01


class SQLiteRecordStore:
    """使用 SQLite 持久化按类别和 ID 寻址的业务记录。"""

    def __init__(self, data_dir: Path) -> None:
        """初始化存储并安全迁移已有目录 JSON 记录。

        参数:
            data_dir: 业务数据目录，数据库和旧 JSON 备份均位于其中。

        异常:
            OSError: 数据目录或旧 JSON 无法读取时抛出。
            ValueError: 旧 JSON 记录损坏、键名非法或与数据库冲突时抛出。
            sqlite3.Error: 数据库无法初始化或迁移时抛出。
        """
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.database_path = self.data_dir / "records.sqlite3"
        self._initialize()

    def write(self, kind: str, record: dict) -> dict:
        """原子写入一条业务记录。

        参数:
            kind: 记录类别。
            record: 必须包含 `id` 的 JSON 可序列化记录。

        返回:
            写入记录的浅拷贝。

        异常:
            KeyError: 记录缺少 `id` 时抛出。
            TypeError: 记录无法序列化为 JSON 时抛出。
            ValueError: 记录类别或 ID 包含路径字符时抛出。
            sqlite3.Error: 数据库写入失败时抛出。
        """
        record_id = record["id"]
        self._validate_key(kind, record_id)
        payload = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO records(kind, id, payload) VALUES (?, ?, ?)
                ON CONFLICT(kind, id) DO UPDATE SET payload = excluded.payload
                """,
                (kind, record_id, payload),
            )
        return record.copy()

    def read(self, kind: str, record_id: str) -> dict:
        """读取一条业务记录。

        参数:
            kind: 记录类别。
            record_id: 记录稳定 ID。

        返回:
            解析后的记录字典。

        异常:
            ValueError: 键名非法、记录不存在或数据库记录不是 JSON 对象时抛出。
            json.JSONDecodeError: 数据库记录内容不是合法 JSON 时抛出。
            sqlite3.Error: 数据库读取失败时抛出。
        """
        self._validate_key(kind, record_id)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT payload FROM records WHERE kind = ? AND id = ?", (kind, record_id)
            ).fetchone()
        if row is None:
            raise ValueError(f"{kind} 记录不存在: {record_id}")
        return self._decode_record(row[0], f"{kind}/{record_id}")

    def delete(self, kind: str, record_id: str) -> bool:
        """删除一条业务记录。

        参数:
            kind: 记录类别。
            record_id: 待删除记录稳定 ID。

        返回:
            记录存在并被删除时返回 True，否则返回 False。

        异常:
            ValueError: 记录类别或 ID 包含路径字符时抛出。
            sqlite3.Error: 数据库删除失败时抛出。
        """
        self._validate_key(kind, record_id)
        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM records WHERE kind = ? AND id = ?", (kind, record_id)
            )
        return cursor.rowcount > 0

    def list_records(self, kind: str) -> list[dict]:
        """按 ID 顺序列出指定类别的全部业务记录。

        参数:
            kind: 记录类别。

        返回:
            指定类别的记录字典列表。

        异常:
            ValueError: 类别非法或数据库记录不是 JSON 对象时抛出。
            json.JSONDecodeError: 数据库记录内容不是合法 JSON 时抛出。
            sqlite3.Error: 数据库读取失败时抛出。
        """
        self._validate_key(kind, "placeholder")
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, payload FROM records WHERE kind = ? ORDER BY id", (kind,)
            ).fetchall()
        return [self._decode_record(payload, f"{kind}/{record_id}") for record_id, payload in rows]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """创建并在使用后关闭启用并发等待的数据库连接。

        返回:
            可在上下文中使用的 SQLite 数据库连接迭代器。

        异常:
            sqlite3.Error: 数据库连接或配置失败时抛出。
        """
        connection = sqlite3.connect(self.database_path, timeout=_LOCK_TIMEOUT_SECONDS)
        try:
            connection.execute(f"PRAGMA busy_timeout = {_LOCK_TIMEOUT_SECONDS * 1000}")
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        """初始化数据库结构并执行一次性旧 JSON 兼容迁移。

        异常:
            OSError: 旧 JSON 无法读取时抛出。
            ValueError: 旧 JSON 记录损坏、键名非法或与数据库冲突时抛出。
            sqlite3.Error: 数据库初始化或迁移失败时抛出。
        """
        with self._connection() as connection:
            self._enable_wal(connection)
            # 立即事务让并发进程串行完成首次建表和迁移，避免部分导入。
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS records("
                "kind TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, "
                "PRIMARY KEY(kind, id))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS metadata("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            migrated = connection.execute(
                "SELECT 1 FROM metadata WHERE key = 'legacy_json_migrated'"
            ).fetchone()
            if migrated is None:
                self._migrate_legacy_json(connection)
                # 旧文件保留为只读兼容备份；标记保证后续 SQLite 更新不会被旧值覆盖。
                connection.execute(
                    "INSERT INTO metadata(key, value) VALUES ('legacy_json_migrated', 'retained')"
                )

    def _migrate_legacy_json(self, connection: sqlite3.Connection) -> None:
        """将已有目录 JSON 记录完整导入当前初始化事务。

        参数:
            connection: 已开启立即事务的 SQLite 连接。

        异常:
            OSError: 旧 JSON 无法读取时抛出。
            ValueError: 旧 JSON 不是对象、键名非法或与数据库记录冲突时抛出。
            json.JSONDecodeError: 旧 JSON 内容不合法时抛出。
            sqlite3.Error: 数据库查询或写入失败时抛出。
        """
        for directory in sorted(path for path in self.data_dir.iterdir() if path.is_dir()):
            paths = sorted(directory.glob("*.json"))
            if not paths:
                continue
            kind = directory.name
            for path in paths:
                record_id = path.stem
                self._validate_key(kind, record_id)
                record = self._decode_record(path.read_text(encoding="utf-8"), str(path))
                if record.get("id") != record_id:
                    raise ValueError(f"旧 JSON 记录 ID 与文件名不一致: {path}")
                payload = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                existing = connection.execute(
                    "SELECT payload FROM records WHERE kind = ? AND id = ?", (kind, record_id)
                ).fetchone()
                if (
                    existing is not None
                    and self._decode_record(existing[0], f"{kind}/{record_id}") != record
                ):
                    raise ValueError(f"旧 JSON 与数据库记录冲突: {kind}/{record_id}")
                connection.execute(
                    "INSERT OR IGNORE INTO records(kind, id, payload) VALUES (?, ?, ?)",
                    (kind, record_id, payload),
                )

    @staticmethod
    def _enable_wal(connection: sqlite3.Connection) -> None:
        """在首次初始化竞争期间等待并启用 WAL 日志模式。

        参数:
            connection: 待配置日志模式的 SQLite 连接。

        异常:
            sqlite3.OperationalError: 等待锁超时或日志模式配置失败时抛出。
        """
        deadline = monotonic() + _LOCK_TIMEOUT_SECONDS
        while True:
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as error:
                # journal_mode 的锁竞争不会稳定遵循 busy_timeout，因此只对锁错误定向等待。
                if "locked" not in str(error).lower() or monotonic() >= deadline:
                    raise
                sleep(_LOCK_RETRY_INTERVAL_SECONDS)

    @staticmethod
    def _validate_key(kind: str, record_id: str) -> None:
        """校验记录类别和 ID 不包含路径字符。

        参数:
            kind: 记录类别。
            record_id: 记录稳定 ID。

        异常:
            ValueError: 类别或 ID 非字符串、为空或包含路径字符时抛出。
        """
        if (
            not isinstance(kind, str)
            or not isinstance(record_id, str)
            or not kind.isidentifier()
            or not record_id
            or Path(record_id).name != record_id
        ):
            raise ValueError("记录类别和 ID 不得包含路径字符")

    @staticmethod
    def _decode_record(payload: str, source: str) -> dict:
        """解析并校验持久化记录是 JSON 对象。

        参数:
            payload: 待解析 JSON 文本。
            source: 用于错误信息的记录来源。

        返回:
            解析后的记录字典。

        异常:
            ValueError: JSON 顶层不是对象时抛出。
            json.JSONDecodeError: JSON 文本不合法时抛出。
        """
        record = json.loads(payload)
        if not isinstance(record, dict):
            raise ValueError(f"业务记录必须是 JSON 对象: {source}")
        return record
