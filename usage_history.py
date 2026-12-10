"""Persistent storage helpers for the app's minimal usage audit history."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import sqlite3

import pymysql


DEFAULT_RETENTION_DAYS = 90
DEFAULT_SQLITE_PATH = Path(__file__).with_name("usage_history.db")


def uses_mysql(database_config=None):
    database_config = database_config or {}
    return bool(
        os.environ.get("COMPANY_AI_DB_INSTANCE")
        or database_config.get("instance_connection_name")
    )


def _connect_mysql(database_config=None):
    database_config = database_config or {}
    instance_connection_name = os.environ.get(
        "COMPANY_AI_DB_INSTANCE",
        database_config.get("instance_connection_name", ""),
    )
    user = os.environ.get("COMPANY_AI_DB_USER", database_config.get("user", ""))
    password = os.environ.get(
        "COMPANY_AI_DB_PASSWORD", database_config.get("password", "")
    )
    database = os.environ.get("COMPANY_AI_DB_NAME", database_config.get("name", ""))

    missing = [
        name
        for name, value in (
            ("COMPANY_AI_DB_INSTANCE", instance_connection_name),
            ("COMPANY_AI_DB_USER", user),
            ("COMPANY_AI_DB_PASSWORD", password),
            ("COMPANY_AI_DB_NAME", database),
        )
        if not value
    ]
    if missing:
        raise RuntimeError("Missing database settings: " + ", ".join(missing))

    return pymysql.connect(
        unix_socket=f"/cloudsql/{instance_connection_name}",
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        connect_timeout=10,
        read_timeout=10,
        write_timeout=10,
        cursorclass=pymysql.cursors.DictCursor,
    )


def _sqlite_path(sqlite_path=None):
    return Path(sqlite_path) if sqlite_path is not None else DEFAULT_SQLITE_PATH


def _retention_cutoff(retention_days):
    if not isinstance(retention_days, int) or retention_days < 1:
        raise ValueError("retention_days must be a positive integer")
    cutoff = datetime.now().astimezone() - timedelta(days=retention_days)
    # The schema stores this sortable ISO-like format as text in both databases.
    return cutoff.strftime("%Y-%m-%d %H:%M:%S")


def purge_expired_usage_history(
    database_config=None,
    sqlite_path=None,
    retention_days=DEFAULT_RETENTION_DAYS,
):
    cutoff = _retention_cutoff(retention_days)

    if uses_mysql(database_config):
        connection = _connect_mysql(database_config)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM usage_history WHERE used_at < %s", (cutoff,)
                )
                deleted_count = cursor.rowcount
            connection.commit()
            return deleted_count
        finally:
            connection.close()

    with sqlite3.connect(_sqlite_path(sqlite_path)) as connection:
        cursor = connection.execute(
            "DELETE FROM usage_history WHERE used_at < ?", (cutoff,)
        )
        return cursor.rowcount


def init_usage_db(database_config=None, sqlite_path=None):
    if uses_mysql(database_config):
        connection = _connect_mysql(database_config)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS usage_history (
                        id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        used_at VARCHAR(40) NOT NULL,
                        user_email VARCHAR(320) NOT NULL,
                        company_name VARCHAR(512),
                        company_url TEXT NOT NULL,
                        status VARCHAR(100) NOT NULL DEFAULT 'unknown',
                        duration_seconds DOUBLE NOT NULL DEFAULT 0,
                        processing_stage VARCHAR(100),
                        error_type VARCHAR(100),
                        fetch_seconds DOUBLE NOT NULL DEFAULT 0,
                        ai_seconds DOUBLE NOT NULL DEFAULT 0,
                        INDEX idx_usage_history_status (status),
                        INDEX idx_usage_history_used_at (used_at)
                    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                    """
                )
                cursor.execute("SHOW COLUMNS FROM usage_history")
                columns = {row["Field"] for row in cursor.fetchall()}
                new_columns = {
                    "processing_stage": "VARCHAR(100) NULL",
                    "error_type": "VARCHAR(100) NULL",
                    "fetch_seconds": "DOUBLE NOT NULL DEFAULT 0",
                    "ai_seconds": "DOUBLE NOT NULL DEFAULT 0",
                }
                for column, column_type in new_columns.items():
                    if column not in columns:
                        cursor.execute(
                            f"ALTER TABLE usage_history "
                            f"ADD COLUMN {column} {column_type}"
                        )
            connection.commit()
        finally:
            connection.close()
        purge_expired_usage_history(database_config)
        return

    with sqlite3.connect(_sqlite_path(sqlite_path)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                used_at TEXT NOT NULL,
                user_email TEXT NOT NULL,
                company_name TEXT,
                company_url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'unknown',
                duration_seconds REAL NOT NULL DEFAULT 0,
                processing_stage TEXT,
                error_type TEXT,
                fetch_seconds REAL NOT NULL DEFAULT 0,
                ai_seconds REAL NOT NULL DEFAULT 0
            )
            """
        )
        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(usage_history)"
            ).fetchall()
        }
        if "status" not in columns:
            connection.execute(
                "ALTER TABLE usage_history "
                "ADD COLUMN status TEXT NOT NULL DEFAULT 'unknown'"
            )
        if "duration_seconds" not in columns:
            connection.execute(
                "ALTER TABLE usage_history "
                "ADD COLUMN duration_seconds REAL NOT NULL DEFAULT 0"
            )
        for column, column_type in {
            "processing_stage": "TEXT",
            "error_type": "TEXT",
            "fetch_seconds": "REAL NOT NULL DEFAULT 0",
            "ai_seconds": "REAL NOT NULL DEFAULT 0",
        }.items():
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE usage_history ADD COLUMN {column} {column_type}"
                )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_history_used_at "
            "ON usage_history (used_at)"
        )

    purge_expired_usage_history(sqlite_path=sqlite_path)


def save_usage_history(
    user_email,
    company_name,
    company_url,
    status,
    duration_seconds,
    processing_stage,
    error_type,
    fetch_seconds,
    ai_seconds,
    database_config=None,
    sqlite_path=None,
):
    used_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    values = (
        used_at,
        user_email,
        (company_name or "").strip(),
        (company_url or "").strip(),
        status,
        round(duration_seconds, 2),
        processing_stage,
        error_type,
        round(fetch_seconds, 2),
        round(ai_seconds, 2),
    )
    columns = (
        "used_at, user_email, company_name, company_url, status, "
        "duration_seconds, processing_stage, error_type, fetch_seconds, ai_seconds"
    )
    placeholders = ", ".join(["%s"] * 10 if uses_mysql(database_config) else ["?"] * 10)

    if uses_mysql(database_config):
        connection = _connect_mysql(database_config)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"INSERT INTO usage_history ({columns}) "
                    f"VALUES ({placeholders})",
                    values,
                )
                record_id = cursor.lastrowid
            connection.commit()
            return record_id
        finally:
            connection.close()

    with sqlite3.connect(_sqlite_path(sqlite_path)) as connection:
        cursor = connection.execute(
            f"INSERT INTO usage_history ({columns}) VALUES ({placeholders})",
            values,
        )
        return cursor.lastrowid


def _history_row(row):
    if isinstance(row, dict):
        values = (
            row["used_at"],
            row["user_email"],
            row["company_name"],
            row["company_url"],
            row["status"],
            row["duration_seconds"],
            row["processing_stage"],
            row["error_type"],
            row["fetch_seconds"],
            row["ai_seconds"],
        )
    else:
        values = row
    return {
        "利用日時": values[0],
        "利用者": values[1],
        "企業名": values[2],
        "企業URL": values[3],
        "結果": values[4],
        "処理時間（秒）": values[5],
        "処理段階": values[6],
        "エラー種別": values[7],
        "ページ取得（秒）": values[8],
        "AI分析（秒）": values[9],
    }


def get_usage_history(database_config=None, sqlite_path=None):
    query = """
        SELECT used_at, user_email, company_name, company_url, status,
               duration_seconds, processing_stage, error_type,
               fetch_seconds, ai_seconds
        FROM usage_history
        ORDER BY id DESC
        LIMIT 500
    """
    if uses_mysql(database_config):
        connection = _connect_mysql(database_config)
        try:
            with connection.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
        finally:
            connection.close()
        return [_history_row(row) for row in rows]

    with sqlite3.connect(_sqlite_path(sqlite_path)) as connection:
        rows = connection.execute(query).fetchall()
    return [_history_row(row) for row in rows]


def delete_usage_history_record(record_id, database_config=None, sqlite_path=None):
    if uses_mysql(database_config):
        connection = _connect_mysql(database_config)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM usage_history WHERE id = %s", (record_id,)
                )
                deleted_count = cursor.rowcount
            connection.commit()
            return deleted_count
        finally:
            connection.close()

    with sqlite3.connect(_sqlite_path(sqlite_path)) as connection:
        cursor = connection.execute(
            "DELETE FROM usage_history WHERE id = ?", (record_id,)
        )
        return cursor.rowcount
