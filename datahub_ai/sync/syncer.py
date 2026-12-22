"""Sync Unity Catalog structure (actual state) into PostgreSQL `uc_*` tables (ADR-020).

What it does:
* FULL: every table read from the provider is compared with PostgreSQL by content hash.
* INCREMENTAL: only tables with `last_altered > watermark - overlap`, or not yet active in PostgreSQL,
  are compared; the rest are counted as skipped. The hash still decides whether anything is written,
  so an overlap never causes duplicate writes (idempotent).
* Objects missing from UC are soft-deleted (`is_deleted`), and restored if they reappear.
* Mass-deletion guard: a run that would soft-delete more than `max_delete_ratio` of the active tables,
  or a provider that returns no tables at all, is ABORTED unless explicitly allowed.

What it never does: write governed definitions, or change Unity Catalog.

Every run is recorded in `metadata_sync_runs` in its own autocommit statements (RUNNING first, final
status last), so a failed run is still logged. All metadata changes of a run happen in ONE
transaction guarded by an advisory lock: a failure or abort leaves PostgreSQL unchanged, and two
syncs never run at the same time.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from datahub_ai.db.serving import refresh_catalog_search
from datahub_ai.metadata.models import TableMetadata
from datahub_ai.metadata.provider import MetadataProvider

from .hashing import column_hash, table_hash

log = logging.getLogger(__name__)

SYNC_LOCK_KEY = 4_206_001                  # app-wide constant for pg_try_advisory_xact_lock
DEFAULT_MAX_DELETE_RATIO = 0.20
DEFAULT_OVERLAP = timedelta(minutes=5)     # re-check tables altered just before the watermark (clock skew)


class SyncMode(str, Enum):
    FULL = "FULL"
    INCREMENTAL = "INCREMENTAL"


class SyncAborted(Exception):
    """A safety check stopped the run; nothing was written."""


@dataclass
class SyncReport:
    run_id: int
    mode: SyncMode
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    watermark_before: datetime | None = None
    watermark_after: datetime | None = None
    message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "SUCCEEDED"

    def to_dict(self) -> dict[str, Any]:
        iso = lambda d: None if d is None else d.isoformat()  # noqa: E731
        return {"run_id": self.run_id, "mode": self.mode.value, "status": self.status, "counts": self.counts,
                "watermark_before": iso(self.watermark_before), "watermark_after": iso(self.watermark_after),
                "message": self.message}


@dataclass(frozen=True)
class UcSnapshot:
    schemas: frozenset[tuple[str, str]]
    tables: dict[str, TableMetadata]          # full_name -> table

    @property
    def max_last_altered(self) -> datetime | None:
        return max((t.last_altered for t in self.tables.values()), default=None)


def read_snapshot(provider: MetadataProvider) -> UcSnapshot:
    schemas: set[tuple[str, str]] = set()
    tables: dict[str, TableMetadata] = {}
    for catalog in provider.list_catalogs():
        for schema in provider.list_schemas(catalog):
            schemas.add((catalog, schema))
            for t in provider.list_tables(catalog, schema):
                tables[t.full_name] = t
    return UcSnapshot(frozenset(schemas), tables)


class Syncer:
    def __init__(self, provider: MetadataProvider, connect: Callable[[], psycopg.Connection], *,
                 provider_name: str = "mock", max_delete_ratio: float = DEFAULT_MAX_DELETE_RATIO,
                 overlap: timedelta = DEFAULT_OVERLAP) -> None:
        if not 0 <= max_delete_ratio <= 1:
            raise ValueError("max_delete_ratio must be between 0 and 1")
        self._provider = provider
        self._connect = connect          # must return an autocommit connection
        self._provider_name = provider_name
        self._max_delete_ratio = max_delete_ratio
        self._overlap = overlap

    # ------------------------------------------------------------------ public

    def run(self, mode: SyncMode = SyncMode.INCREMENTAL, *, allow_mass_delete: bool = False) -> SyncReport:
        with self._connect() as log_conn:
            watermark = log_conn.execute(
                "SELECT watermark_after FROM metadata_sync_runs WHERE status = 'SUCCEEDED' "
                "ORDER BY run_id DESC LIMIT 1").fetchone()
            before = watermark[0] if watermark else None
            run_id = log_conn.execute(
                "INSERT INTO metadata_sync_runs (mode, provider, status, watermark_before) "
                "VALUES (%s, %s, 'RUNNING', %s) RETURNING run_id",
                (mode.value, self._provider_name, before)).fetchone()[0]
            report = SyncReport(run_id, mode, "RUNNING", watermark_before=before)
            counts: Counter[str] = Counter()
            try:
                snapshot = read_snapshot(self._provider)
                if not snapshot.tables:
                    raise SyncAborted("the provider returned no tables; refusing to treat that as "
                                      "'every table was deleted'")
                with self._connect() as conn, conn.transaction():
                    locked = conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (SYNC_LOCK_KEY,)).fetchone()[0]
                    if not locked:
                        raise SyncAborted("another sync run is in progress")
                    candidates = self._apply(conn, run_id, snapshot, mode, before, allow_mass_delete, counts)
                    refresh_catalog_search(conn)     # the search view changes in the same commit
                if mode is SyncMode.INCREMENTAL and before is None:
                    report.message = "no previous successful run: every table was compared"
                report.status = "SUCCEEDED"
                newest = snapshot.max_last_altered
                report.watermark_after = max(d for d in (before, newest) if d is not None)
                log.info("sync run %s compared %d table(s)", run_id, candidates)
            except SyncAborted as e:
                report.status, report.message = "ABORTED", str(e)
                counts.clear()
            except Exception as e:  # noqa: BLE001 -- recorded in the run log, then reported to the caller
                log.exception("sync run %s failed", run_id)
                report.status, report.message = "FAILED", f"{type(e).__name__}: {e}"
                counts.clear()
            report.counts = dict(sorted(counts.items()))
            log_conn.execute(
                "UPDATE metadata_sync_runs SET status = %s, finished_at = now(), watermark_after = %s, "
                "counts = %s, message = %s WHERE run_id = %s",
                (report.status, report.watermark_after, Jsonb(report.counts), report.message, run_id))
            return report

    # ------------------------------------------------------------------ internals

    def _apply(self, conn: psycopg.Connection, run_id: int, snap: UcSnapshot, mode: SyncMode,
               watermark: datetime | None, allow_mass_delete: bool, counts: Counter[str]) -> int:
        # Current state in PostgreSQL.
        pg_schemas = {(c, s): (sid, deleted) for sid, c, s, deleted in conn.execute(
            "SELECT schema_id, catalog_name, schema_name, is_deleted FROM uc_schemas").fetchall()}
        pg_tables = {fn: (tid, h, deleted, altered) for tid, fn, h, deleted, altered in conn.execute(
            "SELECT table_id, full_name, content_hash, is_deleted, uc_last_altered FROM uc_tables").fetchall()}
        active_tables = {fn for fn, (_, _, deleted, _) in pg_tables.items() if not deleted}

        # Safety check before any write.
        tables_to_delete = sorted(active_tables - snap.tables.keys())
        if tables_to_delete and not allow_mass_delete and active_tables:
            ratio = len(tables_to_delete) / len(active_tables)
            if ratio > self._max_delete_ratio:
                raise SyncAborted(
                    f"mass-deletion guard: the run would soft-delete {len(tables_to_delete)} of "
                    f"{len(active_tables)} active tables ({ratio:.0%} > {self._max_delete_ratio:.0%}); "
                    "re-run with --allow-mass-delete if this is intended")

        # Schemas: insert / restore.
        schema_ids: dict[tuple[str, str], int] = {}
        for key in sorted(snap.schemas):
            existing = pg_schemas.get(key)
            if existing is None:
                schema_ids[key] = conn.execute(
                    "INSERT INTO uc_schemas (catalog_name, schema_name, last_changed_run_id) VALUES (%s, %s, %s) "
                    "RETURNING schema_id", (*key, run_id)).fetchone()[0]
                counts["schemas_inserted"] += 1
            else:
                schema_ids[key] = existing[0]
                if existing[1]:
                    conn.execute("UPDATE uc_schemas SET is_deleted = FALSE, deleted_at = NULL, last_changed_at = now(), "
                                 "last_changed_run_id = %s WHERE schema_id = %s", (run_id, existing[0]))
                    counts["schemas_restored"] += 1

        # Tables (and their columns): only candidates are compared.
        cutoff = None if (mode is SyncMode.FULL or watermark is None) else watermark - self._overlap
        compared = 0
        for fn in sorted(snap.tables):
            t = snap.tables[fn]
            existing = pg_tables.get(fn)
            is_candidate = cutoff is None or fn not in active_tables or t.last_altered > cutoff
            if not is_candidate:
                counts["tables_skipped"] += 1
                continue
            compared += 1
            schema_id = schema_ids[(t.catalog, t.schema)]
            h = table_hash(t)
            if existing is None:
                table_id = conn.execute(
                    "INSERT INTO uc_tables (schema_id, table_name, full_name, table_type, uc_comment, uc_last_altered, "
                    "content_hash, last_changed_run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING table_id",
                    (schema_id, t.name, fn, t.table_type, t.comment, t.last_altered, h, run_id)).fetchone()[0]
                self._sync_columns(conn, run_id, table_id, t, counts)
                counts["tables_inserted"] += 1
                continue

            table_id, old_hash, was_deleted, old_altered = existing
            table_changed = old_hash != h or was_deleted
            if table_changed or old_altered != t.last_altered:
                conn.execute(
                    "UPDATE uc_tables SET schema_id = %s, table_type = %s, uc_comment = %s, uc_last_altered = %s, "
                    "content_hash = %s, is_deleted = FALSE, deleted_at = NULL"
                    + (", last_changed_at = now(), last_changed_run_id = %s" if table_changed else "")
                    + " WHERE table_id = %s",
                    (schema_id, t.table_type, t.comment, t.last_altered, h,
                     *((run_id,) if table_changed else ()), table_id))
            columns_changed = self._sync_columns(conn, run_id, table_id, t, counts)
            if was_deleted:
                counts["tables_restored"] += 1
            elif table_changed or columns_changed:
                counts["tables_updated"] += 1
            else:
                counts["tables_unchanged"] += 1

        # Soft deletes: tables (with their columns), then schemas.
        if tables_to_delete:
            ids = [pg_tables[fn][0] for fn in tables_to_delete]
            conn.execute("UPDATE uc_tables SET is_deleted = TRUE, deleted_at = now(), last_changed_at = now(), "
                         "last_changed_run_id = %s WHERE table_id = ANY(%s)", (run_id, ids))
            cur = conn.execute("UPDATE uc_columns SET is_deleted = TRUE, deleted_at = now(), last_changed_at = now(), "
                               "last_changed_run_id = %s WHERE table_id = ANY(%s) AND NOT is_deleted", (run_id, ids))
            counts["tables_deleted"] += len(ids)
            counts["columns_deleted"] += cur.rowcount
        for key, (sid, deleted) in sorted(pg_schemas.items()):
            if not deleted and key not in snap.schemas:
                conn.execute("UPDATE uc_schemas SET is_deleted = TRUE, deleted_at = now(), last_changed_at = now(), "
                             "last_changed_run_id = %s WHERE schema_id = %s", (run_id, sid))
                counts["schemas_deleted"] += 1
        return compared

    @staticmethod
    def _sync_columns(conn: psycopg.Connection, run_id: int, table_id: int, t: TableMetadata,
                      counts: Counter[str]) -> bool:
        """Diff one table's columns; returns True if any column row was written."""
        existing = {name: (cid, h, deleted) for cid, name, h, deleted in conn.execute(
            "SELECT column_id, column_name, content_hash, is_deleted FROM uc_columns WHERE table_id = %s",
            (table_id,)).fetchall()}
        changed = False
        for c in t.columns:
            h = column_hash(c)
            row = existing.get(c.name)
            if row is None:
                conn.execute(
                    "INSERT INTO uc_columns (table_id, column_name, full_name, ordinal_position, data_type, is_nullable, "
                    "uc_comment, content_hash, last_changed_run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (table_id, c.name, f"{t.full_name}.{c.name}", c.position, c.data_type, c.nullable, c.comment,
                     h, run_id))
                counts["columns_inserted"] += 1
                changed = True
            elif row[1] != h or row[2]:
                conn.execute(
                    "UPDATE uc_columns SET ordinal_position = %s, data_type = %s, is_nullable = %s, uc_comment = %s, "
                    "content_hash = %s, is_deleted = FALSE, deleted_at = NULL, last_changed_at = now(), "
                    "last_changed_run_id = %s WHERE column_id = %s",
                    (c.position, c.data_type, c.nullable, c.comment, h, run_id, row[0]))
                counts["columns_restored" if row[2] else "columns_updated"] += 1
                changed = True
        gone = [cid for name, (cid, _, deleted) in existing.items()
                if not deleted and name not in {c.name for c in t.columns}]
        if gone:
            conn.execute("UPDATE uc_columns SET is_deleted = TRUE, deleted_at = now(), last_changed_at = now(), "
                         "last_changed_run_id = %s WHERE column_id = ANY(%s)", (run_id, gone))
            counts["columns_deleted"] += len(gone)
            changed = True
        return changed
