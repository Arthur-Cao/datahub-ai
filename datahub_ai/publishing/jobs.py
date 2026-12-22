"""Publish approved governed definitions to Unity Catalog from `metadata_publish_jobs` (ADR-030).

The queue is filled by the API (in the approval transaction) and by `enqueue_unsynced` (definitions that were never
published, e.g. after the bootstrap import). `run_publish_jobs` works through it:

* Claim ONE due job per transaction with ``FOR UPDATE SKIP LOCKED``: concurrent workers never take the same job,
  and the lock is held only while that one object is published (seconds, not the whole batch).
* Re-read the governed definition. If it moved on to a newer version the job is SUPERSEDED (the newer approval has
  its own job), so only the latest text is ever published.
* Read the current UC comment: equal to the definition -> SKIPPED_UNCHANGED (idempotent); otherwise write it and
  record the replaced comment (DataHub masters definitions, ADR-018: a differing UC comment is overwritten).
* A transient provider error keeps the job PENDING with exponential backoff (no sleeping while holding a lock);
  after `max_attempts` attempts, or on a permanent error, the job is FAILED until a DGO/Admin retries it.
* The linked change request moves to PUBLISHED or PUBLISH_FAILED; every outcome is audited.

Crash safety: if the process dies after writing UC but before the commit, the job stays PENDING and the next run
finds the comment already equal -> SKIPPED_UNCHANGED. Unity Catalog has no transactions, so this "write, then
record; re-check on retry" pattern is what makes the job safe to repeat.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from datahub_ai.metadata.provider import MetadataProvider, ObjectNotFoundError, TransientProviderError

log = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_BACKOFF = timedelta(seconds=30)
_DEFINITIONS = {"TABLE": "table_definitions", "COLUMN": "column_definitions"}     # fixed names, never user input
_ENTRIES = {"TABLE": "catalog_table_entries", "COLUMN": "catalog_column_entries"}


class JobOutcome(StrEnum):
    PUBLISHED = "PUBLISHED"
    SKIPPED_UNCHANGED = "SKIPPED_UNCHANGED"
    SUPERSEDED = "SUPERSEDED"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"      # transient error; the job stays PENDING
    FAILED = "FAILED"


_AUDIT_ACTION = {
    JobOutcome.PUBLISHED: "PUBLISH_SUCCEEDED",
    JobOutcome.SKIPPED_UNCHANGED: "PUBLISH_SKIPPED_UNCHANGED",
    JobOutcome.SUPERSEDED: "PUBLISH_SUPERSEDED",
    JobOutcome.RETRY_SCHEDULED: "PUBLISH_RETRY_SCHEDULED",
    JobOutcome.FAILED: "PUBLISH_FAILED",
}


@dataclass(frozen=True)
class JobResult:
    job_id: int
    object_type: str
    full_name: str
    definition_version: int
    outcome: JobOutcome
    attempts: int
    error: str | None = None


@dataclass
class PublishJobsReport:
    results: list[JobResult] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(r.outcome.value for r in self.results))

    @property
    def ok(self) -> bool:
        return not any(r.outcome is JobOutcome.FAILED for r in self.results)

    @property
    def uc_changed(self) -> bool:
        return any(r.outcome is JobOutcome.PUBLISHED for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "counts": self.counts, "jobs": [
            {"job_id": r.job_id, "object_type": r.object_type, "object": r.full_name,
             "definition_version": r.definition_version, "outcome": r.outcome.value, "attempts": r.attempts,
             "error": r.error} for r in self.results]}


def _split(object_type: str, full_name: str) -> tuple[str, str, str, str | None]:
    parts = full_name.split(".")
    if len(parts) != (4 if object_type == "COLUMN" else 3):
        raise ValueError(f"malformed {object_type.lower()} name: {full_name!r}")
    return parts[0], parts[1], parts[2], parts[3] if object_type == "COLUMN" else None


def _current_comment(provider: MetadataProvider, object_type: str, full_name: str) -> str | None:
    catalog, schema, table, column = _split(object_type, full_name)
    t = provider.get_table(catalog, schema, table)
    if t is None:
        raise ObjectNotFoundError("TABLE", f"{catalog}.{schema}.{table}")
    if column is None:
        return t.comment
    col = t.column(column)
    if col is None:
        raise ObjectNotFoundError("COLUMN", full_name)
    return col.comment


def _write_comment(provider: MetadataProvider, object_type: str, full_name: str, comment: str) -> None:
    catalog, schema, table, column = _split(object_type, full_name)
    if column is None:
        provider.set_table_comment(catalog, schema, table, comment)
    else:
        provider.set_column_comment(catalog, schema, table, column, comment)


def _audit(conn: psycopg.Connection, action: str, job_id: int, details: dict[str, Any]) -> None:
    conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                 "VALUES (NULL, %s, 'PUBLISH_JOB', %s, %s)", (action, str(job_id), Jsonb(details)))


def enqueue_unsynced(conn: psycopg.Connection) -> list[tuple[str, str]]:
    """Queue a job for every governed definition whose UC comment is missing or different (NOT_PUBLISHED, DRIFTED).

    Objects that already have a pending job are left alone. Returns (object_type, full_name) of the new jobs.
    """
    created: list[tuple[str, str]] = []
    with conn.transaction():
        for object_type, view in _ENTRIES.items():
            rows = conn.execute(
                f"INSERT INTO metadata_publish_jobs (object_type, full_name, definition_version) "
                f"SELECT %s, full_name, definition_version FROM {view} "
                f"WHERE sync_status IN ('NOT_PUBLISHED', 'DRIFTED') ORDER BY full_name "
                f"ON CONFLICT (object_type, full_name) WHERE status = 'PENDING' DO NOTHING "
                f"RETURNING object_type, full_name", (object_type,)).fetchall()
            created += [(t, n) for t, n in rows]
        if created:
            conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                         "VALUES (NULL, 'PUBLISH_JOBS_ENQUEUED', 'PUBLISH_JOB', NULL, %s)",
                         (Jsonb({"via": "cli", "count": len(created),
                                 "tables": sum(1 for t, _ in created if t == "TABLE"),
                                 "columns": sum(1 for t, _ in created if t == "COLUMN")}),))
    return created


def run_publish_jobs(conn: psycopg.Connection, provider: MetadataProvider, *, limit: int = 1000,
                     max_attempts: int = DEFAULT_MAX_ATTEMPTS,
                     base_backoff: timedelta = DEFAULT_BASE_BACKOFF) -> PublishJobsReport:
    """Process up to `limit` due jobs, one transaction per job. `conn` must be in autocommit mode."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    report = PublishJobsReport()
    while len(report.results) < limit:
        with conn.transaction():
            row = conn.execute(
                "SELECT job_id, object_type, full_name, definition_version, change_request_id, attempts "
                "FROM metadata_publish_jobs WHERE status = 'PENDING' AND next_attempt_at <= now() "
                "ORDER BY next_attempt_at, job_id LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
            if row is None:
                break
            result = _process(conn, provider, *row, max_attempts=max_attempts, base_backoff=base_backoff)
        report.results.append(result)
        level = logging.WARNING if result.outcome is JobOutcome.FAILED else logging.INFO
        log.log(level, "job %d %s %s: %s%s", result.job_id, result.object_type, result.full_name,
                result.outcome.value, f" ({result.error})" if result.error else "")
    return report


def _process(conn: psycopg.Connection, provider: MetadataProvider, job_id: int, object_type: str, full_name: str,
             version: int, request_id: int | None, attempts: int, *, max_attempts: int,
             base_backoff: timedelta) -> JobResult:
    definition = conn.execute(f"SELECT version, business_definition FROM {_DEFINITIONS[object_type]} "
                              f"WHERE full_name = %s", (full_name,)).fetchone()
    previous: str | None = None
    error: str | None = None
    if definition is None:
        outcome, error = JobOutcome.FAILED, "the governed definition no longer exists"
    elif definition[0] != version:
        outcome = JobOutcome.SUPERSEDED
    else:
        attempts += 1
        try:
            previous = _current_comment(provider, object_type, full_name)
            if previous == definition[1]:
                outcome = JobOutcome.SKIPPED_UNCHANGED
            else:
                _write_comment(provider, object_type, full_name, definition[1])
                outcome = JobOutcome.PUBLISHED
        except TransientProviderError as e:
            outcome = JobOutcome.FAILED if attempts >= max_attempts else JobOutcome.RETRY_SCHEDULED
            error = f"transient error (attempt {attempts}/{max_attempts}): {e}"
        except ObjectNotFoundError as e:
            outcome, error = JobOutcome.FAILED, str(e)
        except Exception as e:  # noqa: BLE001 -- one bad job must not stop the batch; the error is recorded
            outcome, error = JobOutcome.FAILED, f"{type(e).__name__}: {e}"

    if outcome is JobOutcome.RETRY_SCHEDULED:
        delay = base_backoff * 2 ** (attempts - 1)
        conn.execute("UPDATE metadata_publish_jobs SET attempts = %s, last_error = %s, "
                     "next_attempt_at = now() + %s, updated_at = now() WHERE job_id = %s",
                     (attempts, error, delay, job_id))
    else:
        conn.execute("UPDATE metadata_publish_jobs SET status = %s, attempts = %s, last_error = %s, "
                     "previous_comment = %s, updated_at = now(), finished_at = now() WHERE job_id = %s",
                     (outcome.value, attempts, error,
                      previous if outcome is JobOutcome.PUBLISHED else None, job_id))
        if request_id is not None:
            _update_request(conn, request_id, outcome, error)

    details: dict[str, Any] = {"via": "batch", "objectType": object_type, "fullName": full_name,
                               "definitionVersion": version, "attempts": attempts, "changeRequestId": request_id}
    if error:
        details["error"] = error
    if outcome is JobOutcome.PUBLISHED:
        details["replacedExistingComment"] = bool(previous)
    _audit(conn, _AUDIT_ACTION[outcome], job_id, details)
    return JobResult(job_id, object_type, full_name, version, outcome, attempts, error)


def _update_request(conn: psycopg.Connection, request_id: int, outcome: JobOutcome, error: str | None) -> None:
    """Move the change request on: APPROVED -> PUBLISHED | PUBLISH_FAILED (a superseded request stays APPROVED)."""
    target = {JobOutcome.PUBLISHED: "PUBLISHED", JobOutcome.SKIPPED_UNCHANGED: "PUBLISHED",
              JobOutcome.FAILED: "PUBLISH_FAILED"}.get(outcome)
    if target is None:
        return
    row = conn.execute("SELECT status FROM change_requests WHERE request_id = %s FOR UPDATE", (request_id,)).fetchone()
    if row is None or row[0] not in ("APPROVED", "PUBLISH_FAILED") or row[0] == target:
        return
    conn.execute("UPDATE change_requests SET status = %s, version = version + 1, updated_at = now() "
                 "WHERE request_id = %s", (target, request_id))
    note = "published to Unity Catalog" if target == "PUBLISHED" else f"publishing failed: {error}"
    conn.execute("INSERT INTO approval_history (request_id, from_status, to_status, actor_user_id, comment) "
                 "VALUES (%s, %s, %s, NULL, %s)", (request_id, row[0], target, note))
