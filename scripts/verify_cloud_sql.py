"""Run a temporary Cloud SQL write/read/delete check from a Cloud Run Job."""

from datetime import datetime, timedelta
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from usage_history import (  # noqa: E402
    delete_usage_history_record,
    get_usage_history,
    init_usage_db,
    save_usage_history,
    uses_mysql,
    _connect_mysql,
)


def insert_expired_probe(company_name):
    used_at = (datetime.now().astimezone() - timedelta(days=91)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    connection = _connect_mysql()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO usage_history (used_at, user_email, company_name, company_url)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    used_at,
                    "cloudsql-check@example.invalid",
                    company_name,
                    "https://example.invalid/expired-probe",
                ),
            )
            record_id = cursor.lastrowid
        connection.commit()
        return record_id
    finally:
        connection.close()


def main():
    if not uses_mysql():
        raise RuntimeError("Cloud SQL environment variables are not configured")

    init_usage_db()
    marker = f"cloudsql-verification-{uuid.uuid4().hex}"
    expired_marker = f"cloudsql-expired-verification-{uuid.uuid4().hex}"
    record_id = None
    expired_record_id = None
    try:
        expired_record_id = insert_expired_probe(expired_marker)
        init_usage_db()
        if any(row["企業名"] == expired_marker for row in get_usage_history()):
            raise RuntimeError("The 90-day retention cleanup left an expired row")
        expired_record_id = None

        record_id = save_usage_history(
            user_email="cloudsql-check@example.invalid",
            company_name=marker,
            company_url="https://example.invalid/cloudsql-check",
            status="verification",
            duration_seconds=0.01,
            processing_stage="cloud_sql_check",
            error_type=None,
            fetch_seconds=0.01,
            ai_seconds=0,
        )

        history = get_usage_history()
        stored_record = next(
            (row for row in history if row["企業名"] == marker), None
        )
        if stored_record is None:
            raise RuntimeError("Committed test record was not readable")
        if stored_record["結果"] != "verification":
            raise RuntimeError("Read-back fields did not match the inserted record")

        deleted_count = delete_usage_history_record(record_id)
        if deleted_count != 1:
            raise RuntimeError("Test record cleanup did not delete exactly one row")

        history_after_delete = get_usage_history()
        if any(row["企業名"] == marker for row in history_after_delete):
            raise RuntimeError("Test record remained after cleanup")

        print(
            "Cloud SQL write/read/delete and 90-day retention checks passed; "
            "temporary rows removed."
        )
    finally:
        if record_id is not None:
            delete_usage_history_record(record_id)
        if expired_record_id is not None:
            delete_usage_history_record(expired_record_id)


if __name__ == "__main__":
    main()
