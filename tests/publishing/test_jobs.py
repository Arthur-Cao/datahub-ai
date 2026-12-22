"""Publishing approved definitions from metadata_publish_jobs (migration 011, ADR-030)."""

from __future__ import annotations

import json
import threading
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.db import connect
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.metadata.provider import TransientProviderError
from datahub_ai.publishing import JobOutcome, enqueue_unsynced, run_publish_jobs
from datahub_ai.sync import Syncer, SyncMode, status_summary

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
COLUMN = "ecommerce_dev.finance.financial_summary.fiscal_year"
COLUMN_2 = "ecommerce_dev.finance.financial_summary.fiscal_month"
TABLE = "ecommerce_dev.finance.financial_summary"


@pytest.fixture
def governed_db(db, pg_settings, baseline_provider):
    """Synced structure, baseline definitions (all IN_SYNC with the mock UC) and the synthetic users."""
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    result = validate_dictionary(SAMPLE / "data_dictionary.xlsx", baseline_provider)
    import_definitions(db, result.changes, file_name="data_dictionary.xlsx")
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12",
               cost=INSECURE_FAST_COST)
    return db


def _approve(db, full_name: str, text: str, object_type: str = "COLUMN") -> int:
    """What the API's approval does, reduced to the two writes that matter here: new definition version + job."""
    table = "column_definitions" if object_type == "COLUMN" else "table_definitions"
    (version,) = db.execute(f"UPDATE {table} SET business_definition = %s, version = version + 1 "
                            f"WHERE full_name = %s RETURNING version", (text, full_name)).fetchone()
    db.execute("INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version) VALUES (%s, %s, %s)",
               (object_type, full_name, version))
    return version


def _uc_comment(provider, full_name: str) -> str | None:
    catalog, schema, table, column = full_name.split(".")
    return provider.get_table(catalog, schema, table).column(column).comment


def _job(db, full_name: str) -> dict:
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute("SELECT * FROM metadata_publish_jobs WHERE full_name = %s ORDER BY job_id DESC LIMIT 1",
                           (full_name,)).fetchone()


class FlakyProvider:
    """Delegates to the mock provider; comment writes fail with a transient error."""

    def __init__(self, delegate) -> None:
        self._delegate = delegate

    def __getattr__(self, name):
        return getattr(self._delegate, name)

    def set_column_comment(self, *args) -> None:
        raise TransientProviderError("warehouse is starting")


class SerialisedProvider:
    """Thread-safe wrapper for the file-based mock (one writer at a time) that counts comment writes."""

    def __init__(self, delegate) -> None:
        self._delegate, self._lock, self.writes = delegate, threading.Lock(), []

    def get_table(self, *args):
        with self._lock:
            return self._delegate.get_table(*args)

    def set_column_comment(self, catalog, schema, table, column, comment) -> None:
        with self._lock:
            self.writes.append(f"{catalog}.{schema}.{table}.{column}")
            self._delegate.set_column_comment(catalog, schema, table, column, comment)


def test_publishes_the_approved_text_and_keeps_the_replaced_comment(governed_db, baseline_provider):
    old = _uc_comment(baseline_provider, COLUMN)
    new = "Fiscal year of the summary, e.g. 2026 (owner's view)"
    _approve(governed_db, COLUMN, new)
    assert status_summary(governed_db)["COLUMN"]["PENDING_PUBLISH"] == 1

    report = run_publish_jobs(governed_db, baseline_provider)
    assert [(r.full_name, r.outcome) for r in report.results] == [(COLUMN, JobOutcome.PUBLISHED)]
    assert _uc_comment(baseline_provider, COLUMN) == new                   # stored literally, quote included
    job = _job(governed_db, COLUMN)
    assert (job["status"], job["attempts"], job["previous_comment"]) == ("PUBLISHED", 1, old)
    action, details = governed_db.execute("SELECT action, details FROM audit_logs WHERE entity_type = 'PUBLISH_JOB' "
                                          "ORDER BY audit_id DESC LIMIT 1").fetchone()
    assert action == "PUBLISH_SUCCEEDED" and details["replacedExistingComment"] is True
    assert new not in json.dumps(details)                                  # no definition text in the audit log

    assert run_publish_jobs(governed_db, baseline_provider).results == []  # nothing left to do


def test_unchanged_comment_is_skipped_and_old_versions_are_superseded(governed_db, baseline_provider):
    (v1,) = governed_db.execute("SELECT version FROM column_definitions WHERE full_name = %s", (COLUMN,)).fetchone()
    governed_db.execute("INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version) "
                        "VALUES ('COLUMN', %s, %s)", (COLUMN, v1))              # UC already has this text
    governed_db.execute("INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version) "
                        "VALUES ('COLUMN', %s, %s)", (COLUMN_2, v1))
    governed_db.execute("UPDATE column_definitions SET business_definition = 'newer', version = version + 1 "
                        "WHERE full_name = %s", (COLUMN_2,))                    # approved again meanwhile
    before = _uc_comment(baseline_provider, COLUMN_2)

    outcomes = {r.full_name: r.outcome for r in run_publish_jobs(governed_db, baseline_provider).results}
    assert outcomes == {COLUMN: JobOutcome.SKIPPED_UNCHANGED, COLUMN_2: JobOutcome.SUPERSEDED}
    assert _uc_comment(baseline_provider, COLUMN_2) == before              # an old version is never published


def test_transient_errors_back_off_then_fail(governed_db, baseline_provider):
    _approve(governed_db, COLUMN, "retry me")
    flaky = FlakyProvider(baseline_provider)

    report = run_publish_jobs(governed_db, flaky, max_attempts=3, base_backoff=timedelta(minutes=10))
    assert [r.outcome for r in report.results] == [JobOutcome.RETRY_SCHEDULED]
    job = _job(governed_db, COLUMN)
    assert job["status"] == "PENDING" and job["attempts"] == 1 and "attempt 1/3" in job["last_error"]
    assert run_publish_jobs(governed_db, flaky, max_attempts=3).results == []      # not due yet

    governed_db.execute("UPDATE metadata_publish_jobs SET next_attempt_at = now()")
    report = run_publish_jobs(governed_db, flaky, max_attempts=3, base_backoff=timedelta(0))
    assert [r.outcome for r in report.results] == [JobOutcome.RETRY_SCHEDULED, JobOutcome.FAILED]
    assert not report.ok
    job = _job(governed_db, COLUMN)
    assert (job["status"], job["attempts"]) == ("FAILED", 3) and job["finished_at"] is not None


def test_change_request_follows_the_publish_outcome(governed_db, baseline_provider):
    values = json.dumps({"businessName": "x", "businessDefinition": "y", "sensitivity": "INTERNAL"})
    request_ids = []
    for name in (COLUMN, COLUMN_2):
        (rid,) = governed_db.execute(
            "INSERT INTO change_requests (object_type, full_name, base_version, current_values, proposed_values, "
            "status, requester_id, reviewer_id, submitted_at, reviewed_at) "
            "VALUES ('COLUMN', %s, 1, %s, %s, 'APPROVED', 'U003', 'U010', now(), now()) RETURNING request_id",
            (name, values, values)).fetchone()
        version = governed_db.execute("UPDATE column_definitions SET business_definition = %s, version = version + 1 "
                                      "WHERE full_name = %s RETURNING version", (f"text {rid}", name)).fetchone()[0]
        governed_db.execute("INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version, "
                            "change_request_id) VALUES ('COLUMN', %s, %s, %s)", (name, version, rid))
        request_ids.append(rid)

    run_publish_jobs(governed_db, baseline_provider, limit=1)                       # first job succeeds
    run_publish_jobs(governed_db, FlakyProvider(baseline_provider), max_attempts=1)  # second one fails
    rows = dict(governed_db.execute("SELECT request_id, status FROM change_requests").fetchall())
    assert rows == {request_ids[0]: "PUBLISHED", request_ids[1]: "PUBLISH_FAILED"}
    history = governed_db.execute("SELECT from_status, to_status, actor_user_id FROM approval_history "
                                  "ORDER BY history_id").fetchall()
    assert history == [("APPROVED", "PUBLISHED", None), ("APPROVED", "PUBLISH_FAILED", None)]


def test_skip_locked_leaves_a_claimed_job_to_its_worker(governed_db, baseline_provider, pg_settings):
    _approve(governed_db, COLUMN, "claimed elsewhere")
    _approve(governed_db, COLUMN_2, "free")
    with connect(pg_settings) as other, other.transaction():
        other.execute("SELECT 1 FROM metadata_publish_jobs WHERE full_name = %s FOR UPDATE", (COLUMN,))
        report = run_publish_jobs(governed_db, baseline_provider)          # does not wait for the other worker
    assert [r.full_name for r in report.results] == [COLUMN_2]
    assert _job(governed_db, COLUMN)["status"] == "PENDING"


def test_concurrent_workers_publish_each_job_exactly_once(governed_db, baseline_provider, pg_settings):
    names = [n for (n,) in governed_db.execute(
        "SELECT full_name FROM column_definitions ORDER BY full_name LIMIT 30").fetchall()]
    for n in names:
        _approve(governed_db, n, f"concurrent {n}")
    provider = SerialisedProvider(baseline_provider)
    results: list = []
    barrier = threading.Barrier(3)

    def worker() -> None:
        with connect(pg_settings) as conn:
            barrier.wait()
            results.extend(run_publish_jobs(conn, provider).results)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(r.full_name for r in results) == sorted(names)            # every job once, none twice
    assert sorted(provider.writes) == sorted(names)
    assert {r.outcome for r in results} == {JobOutcome.PUBLISHED}


def test_enqueue_unsynced_queues_each_object_once(governed_db, baseline_provider, pg_settings):
    governed_db.execute("UPDATE column_definitions SET business_definition = 'bootstrap text', version = version + 1 "
                        "WHERE full_name = ANY(%s)", ([COLUMN, COLUMN_2],))
    governed_db.execute("UPDATE table_definitions SET business_definition = 'table text', version = version + 1 "
                        "WHERE full_name = %s", (TABLE,))
    assert sorted(enqueue_unsynced(governed_db)) == [("COLUMN", COLUMN_2), ("COLUMN", COLUMN), ("TABLE", TABLE)]
    assert enqueue_unsynced(governed_db) == []
    with pytest.raises(psycopg.errors.UniqueViolation, match="metadata_publish_jobs_one_pending_uidx"):
        governed_db.execute("INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version) "
                            "VALUES ('TABLE', %s, 2)", (TABLE,))

    assert run_publish_jobs(governed_db, baseline_provider).counts == {"PUBLISHED": 3}
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.INCREMENTAL)
    summary = status_summary(governed_db)
    assert all(n == 0 for s, n in summary["TABLE"].items() if s != "IN_SYNC")
    assert all(n == 0 for s, n in summary["COLUMN"].items() if s != "IN_SYNC")
