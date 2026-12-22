"""Publish MODIFIED changes from the validator as Unity Catalog comments.

For every change the publisher re-reads the current comment immediately before writing:

* current == new comment          -> SKIPPED_UNCHANGED (re-running a publish is safe: idempotent)
* current != comment seen at preview time -> CONFLICT (someone changed it since; never overwrite blindly)
* otherwise                       -> write it -> PUBLISHED

Transient provider errors are retried with exponential backoff; other errors fail the item
immediately. Items are independent: Unity Catalog has no multi-object transaction, so one
failure does not stop the others, and a re-run finishes the remaining work.

Since Phase 5c the CLI uses this class only for the data dictionary preview (dry run); approved governed
definitions are published by `jobs.run_publish_jobs` (ADR-030).
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TypeVar

from datahub_ai.ingestion.validator import Change
from datahub_ai.metadata.comment_sql import comment_on_column_sql, comment_on_table_sql
from datahub_ai.metadata.identifiers import InvalidIdentifierError
from datahub_ai.metadata.mock_provider import utc_now
from datahub_ai.metadata.provider import MetadataProvider, ObjectNotFoundError, TransientProviderError

log = logging.getLogger(__name__)
T = TypeVar("T")


class PublishStatus(StrEnum):
    PUBLISHED = "PUBLISHED"
    WOULD_PUBLISH = "WOULD_PUBLISH"          # dry run only
    SKIPPED_UNCHANGED = "SKIPPED_UNCHANGED"
    CONFLICT = "CONFLICT"
    FAILED = "FAILED"


@dataclass(frozen=True)
class PublishItemResult:
    object_type: str
    full_name: str
    status: PublishStatus
    attempts: int
    sql: str                                 # the equivalent Databricks statement (for preview and audit)
    error: str | None = None


@dataclass
class PublishReport:
    run_id: str
    dry_run: bool
    started_at: datetime
    finished_at: datetime | None = None
    items: list[PublishItemResult] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(i.status.value for i in self.items))

    @property
    def ok(self) -> bool:
        return not any(i.status in (PublishStatus.FAILED, PublishStatus.CONFLICT) for i in self.items)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "dry_run": self.dry_run,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "ok": self.ok,
            "counts": self.counts,
            "items": [
                {"object_type": i.object_type, "object": i.full_name, "status": i.status.value,
                 "attempts": i.attempts, "error": i.error}
                for i in self.items
            ],
        }


class _RetriesExhausted(Exception):
    def __init__(self, attempts: int, cause: TransientProviderError) -> None:
        super().__init__(str(cause))
        self.attempts = attempts


class Publisher:
    def __init__(self, provider: MetadataProvider, *, max_attempts: int = 3, base_delay_s: float = 0.5,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], datetime] = utc_now) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._provider = provider
        self._max_attempts = max_attempts
        self._base_delay_s = base_delay_s
        self._sleep = sleep
        self._clock = clock

    def publish(self, changes: Iterable[Change], *, dry_run: bool = False, run_id: str | None = None) -> PublishReport:
        report = PublishReport(run_id=run_id or uuid.uuid4().hex, dry_run=dry_run, started_at=self._clock())
        log.info("publish run %s started (dry_run=%s)", report.run_id, dry_run)
        for change in changes:
            item = self._publish_one(change, dry_run)
            report.items.append(item)
            level = logging.WARNING if item.status in (PublishStatus.FAILED, PublishStatus.CONFLICT) else logging.INFO
            log.log(level, "%s %s attempts=%d%s", item.status.value, item.full_name, item.attempts,
                    f" error={item.error}" if item.error else "")
        report.finished_at = self._clock()
        log.info("publish run %s finished: %s", report.run_id, report.counts)
        return report

    # ------------------------------------------------------------------ one object

    def _publish_one(self, c: Change, dry_run: bool) -> PublishItemResult:
        try:
            sql = (comment_on_column_sql(c.catalog, c.schema, c.table, c.column, c.new_comment) if c.column
                   else comment_on_table_sql(c.catalog, c.schema, c.table, c.new_comment))
        except (InvalidIdentifierError, TypeError) as e:
            return PublishItemResult(c.object_type, c.full_name, PublishStatus.FAILED, 0, "", str(e))

        def result(status: PublishStatus, attempts: int, error: str | None = None) -> PublishItemResult:
            return PublishItemResult(c.object_type, c.full_name, status, attempts, sql, error)

        if c.change_type == "UNCHANGED":
            return result(PublishStatus.SKIPPED_UNCHANGED, 0)

        attempts = 0
        try:
            current, n = self._retry(lambda: self._current_comment(c))
            attempts += n
            if current == c.new_comment:
                return result(PublishStatus.SKIPPED_UNCHANGED, attempts)
            if current != c.current_comment:
                return result(PublishStatus.CONFLICT, attempts,
                              "comment changed since the preview; re-validate the file before publishing")
            if dry_run:
                return result(PublishStatus.WOULD_PUBLISH, attempts)
            _, n = self._retry(lambda: self._write(c))
            return result(PublishStatus.PUBLISHED, attempts + n)
        except _RetriesExhausted as e:
            return result(PublishStatus.FAILED, attempts + e.attempts, f"transient error after retries: {e}")
        except ObjectNotFoundError as e:
            return result(PublishStatus.FAILED, attempts + 1, str(e))
        except Exception as e:   # noqa: BLE001 - one bad item must not stop the run; the error is reported
            return result(PublishStatus.FAILED, attempts + 1, f"{type(e).__name__}: {e}")

    def _current_comment(self, c: Change) -> str | None:
        table = self._provider.get_table(c.catalog, c.schema, c.table)
        if table is None:
            raise ObjectNotFoundError("TABLE", f"{c.catalog}.{c.schema}.{c.table}")
        if c.column is None:
            return table.comment
        col = table.column(c.column)
        if col is None:
            raise ObjectNotFoundError("COLUMN", c.full_name)
        return col.comment

    def _write(self, c: Change) -> None:
        if c.column:
            self._provider.set_column_comment(c.catalog, c.schema, c.table, c.column, c.new_comment)
        else:
            self._provider.set_table_comment(c.catalog, c.schema, c.table, c.new_comment)

    def _retry(self, fn: Callable[[], T]) -> tuple[T, int]:
        """Run `fn`, retrying TransientProviderError. Returns (result, attempts used)."""
        for attempt in range(1, self._max_attempts + 1):
            try:
                return fn(), attempt
            except TransientProviderError as e:
                if attempt == self._max_attempts:
                    raise _RetriesExhausted(attempt, e) from e
                delay = self._base_delay_s * 2 ** (attempt - 1)
                log.info("transient error (attempt %d/%d), retrying in %.1fs: %s",
                         attempt, self._max_attempts, delay, e)
                self._sleep(delay)
        raise AssertionError("unreachable")


def append_run_log(path: Path, report: PublishReport) -> None:
    """Append one JSON line per publish run (no comment text, only objects and outcomes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(report.to_dict(), ensure_ascii=False) + "\n")
