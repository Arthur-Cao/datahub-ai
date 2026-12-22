"""Behaviour tracking (migration 012): constraints, the sample-activity loader and the retention purge."""

from __future__ import annotations

import csv
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from datahub_ai.activity import load_sample_activity, purge_activity
from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.db import connect
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.sync import Syncer, SyncMode

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "sample_data"
ACTIVITY_CSV = SAMPLE / "user_activity.csv"
REFERENCE = datetime(2026, 12, 22, 9, 30, tzinfo=UTC)
HEADER = ["event_id", "user_id", "catalog_name", "schema_name", "table_name", "column_name", "action_type",
          "search_keyword", "event_timestamp"]
BUSINESS_USER = "U003"     # jill.rhodes
ENGINEER = "U001"          # danielle.johnson


@pytest.fixture
def governed_db(db, pg_settings, baseline_provider):
    """Synced structure, baseline definitions (sensitivity) and the 50 synthetic users."""
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    result = validate_dictionary(SAMPLE / "data_dictionary.xlsx", baseline_provider)
    import_definitions(db, result.changes, file_name="data_dictionary.xlsx")
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12",
               cost=INSECURE_FAST_COST)
    return db


def _restricted_column(db) -> list[str]:
    (full_name,) = db.execute("SELECT full_name FROM catalog_column_entries WHERE sensitivity = 'RESTRICTED' "
                              "ORDER BY full_name LIMIT 1").fetchone()
    return full_name.split(".")


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def test_loads_the_sample_once_with_a_time_shift(governed_db):
    report = load_sample_activity(governed_db, ACTIVITY_CSV, reference=REFERENCE)
    with ACTIVITY_CSV.open(encoding="utf-8", newline="") as f:
        total = sum(1 for _ in csv.DictReader(f))
    assert total == 10_008
    assert report.loaded + sum(report.skipped.values()) == total
    # The synthetic data follows ADR-009 and the catalog spec: nothing should need skipping.
    assert report.skipped == {} and report.loaded == total

    # The sample ends 2026-11-30; the last event moves to the day before the reference, time of day kept.
    assert report.shift_days == 21
    assert report.last_event.astimezone(UTC).date() == date(2026, 12, 21)
    assert report.last_event.astimezone(UTC).time().isoformat() == "23:59:54"
    by_type = dict(governed_db.execute("SELECT action_type, count(*) FROM user_activity GROUP BY 1").fetchall())
    assert by_type == {"SEARCH": 1453, "VIEW_TABLE": 3312, "VIEW_COLUMN": 5015, "CLICK_RECOMMENDATION": 228}
    assert governed_db.execute("SELECT count(*) FROM user_activity WHERE source <> 'SAMPLE' "
                               "OR external_ref IS NULL").fetchone()[0] == 0

    audit = governed_db.execute("SELECT details FROM audit_logs WHERE action = 'ACTIVITY_SAMPLE_LOADED'").fetchone()
    assert audit[0]["loaded"] == total and audit[0]["via"] == "cli"

    again = load_sample_activity(governed_db, ACTIVITY_CSV, reference=REFERENCE + timedelta(days=40))
    assert again.loaded == 0 and again.skipped == {"already loaded": total}
    assert governed_db.execute("SELECT count(*) FROM user_activity").fetchone()[0] == total


def test_no_shift_keeps_the_original_timestamps(governed_db):
    report = load_sample_activity(governed_db, ACTIVITY_CSV, reference=None)
    assert report.shift_days == 0
    assert report.first_event == datetime(2026, 6, 4, 3, 27, 31, tzinfo=UTC)
    assert report.last_event == datetime(2026, 11, 30, 23, 59, 54, tzinfo=UTC)


def test_loader_skip_rules_and_keyword_normalisation(governed_db, tmp_path):
    cat, sch, tbl, col = _restricted_column(governed_db)
    ts = "2026-11-01T10:00:00Z"
    rows = [
        ["T1", ENGINEER, "", "", "", "", "SEARCH", "  Customer    ID ", ts],             # loaded, normalised
        ["T2", ENGINEER, cat, sch, tbl, col, "VIEW_COLUMN", "", ts],                     # loaded (may see it)
        ["T3", BUSINESS_USER, cat, sch, tbl, col, "VIEW_COLUMN", "", ts],                # ADR-009
        ["T4", "U999", cat, sch, tbl, "", "VIEW_TABLE", "", ts],                         # unknown user
        ["T5", ENGINEER, cat, sch, "no_such_table", "", "VIEW_TABLE", "", ts],           # unknown object
        ["T6", ENGINEER, cat, sch, tbl, "", "SEARCH", "orders", ts],                     # SEARCH with a table
        ["T7", ENGINEER, cat, sch, tbl, col, "VIEW_TABLE", "", ts],                      # VIEW_TABLE with a column
        ["T8", ENGINEER, cat, sch, tbl, "", "DOWNLOAD", "", ts],                         # unknown action
        ["T1", ENGINEER, cat, sch, tbl, "", "VIEW_TABLE", "", ts],                       # duplicate event id
    ]
    report = load_sample_activity(governed_db, _write_csv(tmp_path / "a.csv", rows), reference=None)
    assert report.loaded == 2
    assert report.skipped == {
        "a Business User cannot view a RESTRICTED column": 1,
        "unknown user (run `users load` first)": 1,
        "unknown table or column (run `sync` first)": 1,
        "invalid event": 3,
        "duplicate event id in the file": 1,
    }
    keywords = [k for (k,) in governed_db.execute("SELECT search_keyword FROM user_activity "
                                                  "WHERE search_keyword IS NOT NULL")]
    assert keywords == ["customer id"]


def test_missing_csv_column_is_rejected_before_loading(governed_db, tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("event_id,user_id\nE1,U001\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing column"):
        load_sample_activity(governed_db, path, reference=None)
    assert governed_db.execute("SELECT count(*) FROM user_activity").fetchone()[0] == 0


@pytest.mark.parametrize("values", [
    ("SEARCH", None, None, None, None, None),                          # SEARCH without a keyword
    ("SEARCH", "c", "s", "t", None, "orders"),                         # SEARCH with a table
    ("VIEW_TABLE", "c", "s", None, None, None),                        # VIEW_TABLE without a table
    ("VIEW_TABLE", "c", "s", "t", "col", None),                        # VIEW_TABLE with a column
    ("VIEW_COLUMN", "c", "s", "t", None, None),                        # VIEW_COLUMN without a column
    ("CLICK_RECOMMENDATION", "c", "s", "t", None, "orders"),           # click with a keyword
    ("DOWNLOAD", "c", "s", "t", None, None),                           # unknown action
    ("SEARCH", None, None, None, None, "Orders"),                      # keyword not normalised
    ("SEARCH", None, None, None, None, "two  spaces"),
    ("SEARCH", None, None, None, None, " padded"),
    ("SEARCH", None, None, None, None, "x" * 101),
])
def test_check_constraints_reject_malformed_events(governed_db, values):
    with pytest.raises(psycopg.errors.CheckViolation):
        governed_db.execute("INSERT INTO user_activity (user_id, action_type, catalog_name, schema_name, table_name, "
                            "column_name, search_keyword) VALUES (%s, %s, %s, %s, %s, %s, %s)", (ENGINEER, *values))


def test_sample_rows_need_an_external_ref_and_ui_rows_must_not_have_one(governed_db):
    insert = ("INSERT INTO user_activity (user_id, action_type, search_keyword, source, external_ref) "
              "VALUES (%s, 'SEARCH', 'orders', %s, %s)")
    with pytest.raises(psycopg.errors.CheckViolation):
        governed_db.execute(insert, (ENGINEER, "SAMPLE", None))
    with pytest.raises(psycopg.errors.CheckViolation):
        governed_db.execute(insert, (ENGINEER, "UI", "E1"))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        governed_db.execute(insert, ("U999", "UI", None))


def test_purge_deletes_only_events_past_the_retention_period(governed_db):
    insert = ("INSERT INTO user_activity (user_id, action_type, search_keyword, occurred_at) "
              "VALUES (%s, 'SEARCH', %s, now() - make_interval(days => %s))")
    for keyword, age in (("old one", 400), ("old two", 366), ("recent", 10)):
        governed_db.execute(insert, (ENGINEER, keyword, age))

    dry = purge_activity(governed_db, 365, dry_run=True)
    assert dry.events == 2 and dry.dry_run
    assert governed_db.execute("SELECT count(*) FROM user_activity").fetchone()[0] == 3
    assert governed_db.execute("SELECT count(*) FROM audit_logs WHERE action = 'ACTIVITY_PURGED'").fetchone()[0] == 0

    report = purge_activity(governed_db, 365)
    assert report.events == 2
    assert [k for (k,) in governed_db.execute("SELECT search_keyword FROM user_activity")] == ["recent"]
    (details,) = governed_db.execute("SELECT details FROM audit_logs WHERE action = 'ACTIVITY_PURGED'").fetchone()
    assert details["deleted"] == 2 and details["olderThanDays"] == 365
    assert "recent" not in json.dumps(details) and "old one" not in json.dumps(details)

    with pytest.raises(ValueError, match="at least 1"):
        purge_activity(governed_db, 0)
