"""Read the reconciliation views: governed definitions (desired) vs Unity Catalog (actual)."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

SYNC_STATUSES = ("IN_SYNC", "PENDING_PUBLISH", "NOT_PUBLISHED", "DRIFTED", "UNDOCUMENTED", "ORPHANED")
_VIEWS = {"TABLE": "catalog_table_entries", "COLUMN": "catalog_column_entries"}   # fixed names, never user input


def status_summary(conn: psycopg.Connection) -> dict[str, dict[str, int]]:
    """{"TABLE": {status: count, ...}, "COLUMN": {...}} with every status present (0 if none)."""
    summary: dict[str, dict[str, int]] = {}
    for object_type, view in _VIEWS.items():
        counts = dict.fromkeys(SYNC_STATUSES, 0)
        for status, n in conn.execute(f"SELECT sync_status, count(*) FROM {view} GROUP BY sync_status").fetchall():
            counts[status] = n
        summary[object_type] = counts
    return summary


def entries_with_status(conn: psycopg.Connection, statuses: tuple[str, ...], limit: int = 100) -> list[dict[str, Any]]:
    """Tables and columns whose status is in `statuses`, ordered by name."""
    unknown = set(statuses) - set(SYNC_STATUSES)
    if unknown:
        raise ValueError(f"unknown status: {', '.join(sorted(unknown))}")
    rows: list[dict[str, Any]] = []
    with conn.cursor(row_factory=dict_row) as cur:
        for object_type, view in _VIEWS.items():
            cur.execute(f"SELECT %s AS object_type, full_name, sync_status, uc_comment, business_definition "
                        f"FROM {view} WHERE sync_status = ANY(%s) ORDER BY full_name LIMIT %s",
                        (object_type, list(statuses), limit))
            rows += cur.fetchall()
    return rows
