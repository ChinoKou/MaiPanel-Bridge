"""SQLAlchemy SQLite WAL 引擎初始化与基于 PRAGMA user_version 的表结构迁移。"""

import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import URL, Connection, Engine, create_engine, event, inspect, text

from .models import BridgeBase

CURRENT_SCHEMA_VERSION = 1


def _ensure_column(connection: Connection, table: str, column: str, definition: str) -> None:
    inspector = inspect(connection)
    existing_columns = {str(item["name"]) for item in inspector.get_columns(table)}
    if column not in existing_columns:
        connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def _migrate_v0_to_v1(connection: Connection) -> None:
    """新建或从无版本号旧库（v0）升级至 v1 完整表结构。"""
    BridgeBase.metadata.create_all(bind=connection)
    _ensure_column(connection, "public_nodes", "response_time_ms", "INTEGER")
    _ensure_column(connection, "bridge_identity", "session_master_key_hex", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(connection, "bridge_settings", "session_ttl_hours", "INTEGER NOT NULL DEFAULT 168")
    _ensure_column(connection, "authorized_devices", "session_version", "INTEGER NOT NULL DEFAULT 1")


_MIGRATIONS: dict[int, Callable[[Connection], None]] = {
    1: _migrate_v0_to_v1,
}


def get_schema_version(connection: Connection | sqlite3.Connection) -> int:
    """读取当前 SQLite 数据库的 PRAGMA user_version。"""
    if isinstance(connection, sqlite3.Connection):
        row = connection.execute("PRAGMA user_version").fetchone()
    else:
        row = connection.execute(text("PRAGMA user_version")).fetchone()
    return int(row[0]) if row is not None else 0


def _configure_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def initialize_database_engine(database_path: Path) -> Engine:
    """创建 SQLAlchemy SQLite 引擎，启用 WAL 并按 PRAGMA user_version 事务化迁移至最新版本。"""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    url = URL.create("sqlite", database=str(database_path))
    engine = create_engine(
        url,
        connect_args={"timeout": 30.0, "check_same_thread": False},
    )
    event.listen(engine, "connect", _configure_sqlite_pragmas)
    try:
        with engine.connect() as conn:
            current_version = get_schema_version(conn)
        if current_version > CURRENT_SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库架构版本 ({current_version}) 高于当前插件支持的版本 ({CURRENT_SCHEMA_VERSION})，请升级插件后重试"
            )

        for next_version in range(current_version + 1, CURRENT_SCHEMA_VERSION + 1):
            migrator = _MIGRATIONS[next_version]
            with engine.begin() as conn:
                migrator(conn)
                conn.execute(text(f"PRAGMA user_version = {next_version}"))
    except Exception:
        engine.dispose()
        raise

    try:
        os.chmod(database_path, 0o600)
    except OSError:
        pass
    return engine
