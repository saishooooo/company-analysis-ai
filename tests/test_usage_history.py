from datetime import datetime, timedelta
import sqlite3

from usage_history import (
    DEFAULT_RETENTION_DAYS,
    delete_usage_history_record,
    get_usage_history,
    init_usage_db,
    purge_expired_usage_history,
    save_usage_history,
)


def test_usage_history_write_read_and_delete(tmp_path):
    database_path = tmp_path / "usage.db"
    init_usage_db(sqlite_path=database_path)

    record_id = save_usage_history(
        "tester@example.invalid",
        "Example Company",
        "https://example.invalid",
        "成功",
        1.234,
        "完了",
        None,
        0.4,
        0.8,
        sqlite_path=database_path,
    )

    rows = get_usage_history(sqlite_path=database_path)
    assert len(rows) == 1
    assert rows[0]["企業名"] == "Example Company"
    assert rows[0]["利用者"] == "tester@example.invalid"
    assert rows[0]["結果"] == "成功"
    assert rows[0]["処理時間（秒）"] == 1.23

    assert delete_usage_history_record(record_id, sqlite_path=database_path) == 1
    assert get_usage_history(sqlite_path=database_path) == []


def test_expired_history_is_purged_and_recent_history_is_kept(tmp_path):
    database_path = tmp_path / "usage.db"
    init_usage_db(sqlite_path=database_path)
    now = datetime.now().astimezone()
    expired = (now - timedelta(days=DEFAULT_RETENTION_DAYS + 1)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    recent = (now - timedelta(days=DEFAULT_RETENTION_DAYS - 1)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    with sqlite3.connect(database_path) as connection:
        for used_at, company_name in (
            (expired, "expired"),
            (recent, "recent"),
        ):
            connection.execute(
                """
                INSERT INTO usage_history (used_at, user_email, company_name, company_url)
                VALUES (?, ?, ?, ?)
                """,
                (used_at, "tester@example.invalid", company_name, "https://example.invalid"),
            )

    # The app initializes its store on each authorized request, which runs cleanup.
    init_usage_db(sqlite_path=database_path)
    rows = get_usage_history(sqlite_path=database_path)
    assert [row["企業名"] for row in rows] == ["recent"]

    assert purge_expired_usage_history(sqlite_path=database_path) == 0


def test_retention_days_must_be_positive(tmp_path):
    database_path = tmp_path / "usage.db"
    init_usage_db(sqlite_path=database_path)

    try:
        purge_expired_usage_history(sqlite_path=database_path, retention_days=0)
    except ValueError as error:
        assert "positive integer" in str(error)
    else:
        raise AssertionError("Expected invalid retention period to fail")
