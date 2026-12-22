"""Load sample_data/user_activity.csv into user_activity (Phase 6, ADR-031).

Staging-then-merge, like a warehouse load: COPY the file into a temporary table, classify every row in SQL, then
insert the good rows in one statement. One transaction: the file loads completely or not at all.

Rules (rows that break them are skipped and counted by reason, never loaded half-way):
  * idempotent: a row whose event id (external_ref, e.g. E000001) is already loaded is skipped;
  * the user must exist (`users load` first) and the event must have the fields its type needs;
  * the table or column must be in the catalog (`sync` first);
  * a Business User never views a RESTRICTED column (ADR-009): such rows are skipped.

Time shift: the sample ends on 2026-11-30 (the generator's REFERENCE_TIME). Loaded as is, "popular in the last
30 days" would be empty a month later. By default every event is moved by the same whole number of days so the
last one falls on the day before `reference`; order, gaps, weekdays shift together and the time of day is kept.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

CSV_COLUMNS = ("event_id", "user_id", "catalog_name", "schema_name", "table_name", "column_name", "action_type",
               "search_keyword", "event_timestamp")

SKIP_INVALID = "invalid event"
SKIP_ALREADY_LOADED = "already loaded"
SKIP_UNKNOWN_USER = "unknown user (run `users load` first)"
SKIP_UNKNOWN_OBJECT = "unknown table or column (run `sync` first)"
SKIP_RESTRICTED = "a Business User cannot view a RESTRICTED column"
SKIP_DUPLICATE = "duplicate event id in the file"


@dataclass
class ActivityLoadReport:
    loaded: int = 0
    skipped: dict[str, int] = field(default_factory=dict)       # reason -> number of rows
    shift_days: int = 0
    first_event: datetime | None = None                         # after the shift, over the loaded rows
    last_event: datetime | None = None

    def to_dict(self) -> dict:
        return {"loaded": self.loaded, "skipped": dict(self.skipped), "shiftDays": self.shift_days,
                "firstEvent": self.first_event.isoformat() if self.first_event else None,
                "lastEvent": self.last_event.isoformat() if self.last_event else None}


def _read_rows(csv_path: Path) -> list[tuple]:
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = set(CSV_COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{csv_path.name}: missing column(s) {', '.join(sorted(missing))}")
        return [tuple((r[c] or "").strip() or None for c in CSV_COLUMNS) for r in reader]


# The shape rule mirrors the CHECK constraint of migration 012 (fields required per event type).
_CLASSIFY = f"""
WITH objects AS MATERIALIZED (
    SELECT 'TABLE' AS kind, full_name, NULL::text AS sensitivity FROM catalog_table_entries
    UNION ALL
    SELECT 'COLUMN', full_name, sensitivity FROM catalog_column_entries
)
UPDATE activity_stage s SET skip_reason = CASE
    WHEN s.event_id IS NULL OR s.event_timestamp IS NULL THEN '{SKIP_INVALID}'
    WHEN EXISTS (SELECT 1 FROM user_activity a WHERE a.external_ref = s.event_id) THEN '{SKIP_ALREADY_LOADED}'
    WHEN NOT EXISTS (SELECT 1 FROM users u WHERE u.user_id = s.user_id) THEN '{SKIP_UNKNOWN_USER}'
    WHEN NOT (CASE s.action_type
        WHEN 'SEARCH' THEN s.search_keyword IS NOT NULL AND s.catalog_name IS NULL AND s.schema_name IS NULL
                           AND s.table_name IS NULL AND s.column_name IS NULL
        WHEN 'VIEW_COLUMN' THEN s.search_keyword IS NULL AND s.catalog_name IS NOT NULL
                           AND s.schema_name IS NOT NULL AND s.table_name IS NOT NULL AND s.column_name IS NOT NULL
        WHEN 'VIEW_TABLE' THEN s.search_keyword IS NULL AND s.catalog_name IS NOT NULL
                           AND s.schema_name IS NOT NULL AND s.table_name IS NOT NULL AND s.column_name IS NULL
        WHEN 'CLICK_RECOMMENDATION' THEN s.search_keyword IS NULL AND s.catalog_name IS NOT NULL
                           AND s.schema_name IS NOT NULL AND s.table_name IS NOT NULL AND s.column_name IS NULL
        ELSE false END) THEN '{SKIP_INVALID}'
    WHEN s.action_type <> 'SEARCH' AND NOT EXISTS (
        SELECT 1 FROM objects o
         WHERE o.kind = CASE WHEN s.column_name IS NULL THEN 'TABLE' ELSE 'COLUMN' END
           AND o.full_name = concat_ws('.', s.catalog_name, s.schema_name, s.table_name, s.column_name))
        THEN '{SKIP_UNKNOWN_OBJECT}'
    WHEN s.action_type = 'VIEW_COLUMN' AND EXISTS (
        SELECT 1 FROM objects o JOIN users u ON u.user_id = s.user_id
         WHERE o.kind = 'COLUMN'
           AND o.full_name = concat_ws('.', s.catalog_name, s.schema_name, s.table_name, s.column_name)
           AND o.sensitivity = 'RESTRICTED' AND u.role = 'BUSINESS_USER')
        THEN '{SKIP_RESTRICTED}'
END
"""


def load_sample_activity(conn: psycopg.Connection, csv_path: Path, *,
                         reference: datetime | None) -> ActivityLoadReport:
    """Load the sample events; `reference=None` keeps the original timestamps (no shift)."""
    rows = _read_rows(csv_path)
    report = ActivityLoadReport()
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE activity_stage (event_id text, user_id text, catalog_name text, "
                     "schema_name text, table_name text, column_name text, action_type text, search_keyword text, "
                     "event_timestamp timestamptz, skip_reason text) ON COMMIT DROP")
        with conn.cursor() as cur, cur.copy(f"COPY activity_stage ({', '.join(CSV_COLUMNS)}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
        # Same normalisation as the API: trimmed, lower case, single spaces, at most 100 characters.
        conn.execute(r"UPDATE activity_stage SET search_keyword = NULLIF(btrim(left(lower("
                     r"regexp_replace(btrim(search_keyword), '\s+', ' ', 'g')), 100)), '')")
        conn.execute(_CLASSIFY)

        if reference is not None:
            (last,) = conn.execute("SELECT max(event_timestamp) FROM activity_stage WHERE skip_reason IS NULL"
                                   ).fetchone()
            if last is not None:
                report.shift_days = (reference.date() - last.date()).days - 1

        cur = conn.execute(
            "INSERT INTO user_activity (user_id, action_type, catalog_name, schema_name, table_name, column_name, "
            "search_keyword, occurred_at, source, external_ref) "
            "SELECT user_id, action_type, catalog_name, schema_name, table_name, column_name, search_keyword, "
            "event_timestamp + make_interval(days => %s), 'SAMPLE', event_id "
            "FROM activity_stage WHERE skip_reason IS NULL ORDER BY event_timestamp, event_id "
            "ON CONFLICT (external_ref) DO NOTHING "
            "RETURNING occurred_at", (report.shift_days,))
        times = [t for (t,) in cur.fetchall()]
        report.loaded = len(times)
        if times:
            report.first_event, report.last_event = min(times), max(times)
        report.skipped = {reason: n for reason, n in conn.execute(
            "SELECT skip_reason, count(*) FROM activity_stage WHERE skip_reason IS NOT NULL GROUP BY 1 ORDER BY 1")}
        (candidates,) = conn.execute("SELECT count(*) FROM activity_stage WHERE skip_reason IS NULL").fetchone()
        if candidates > report.loaded:
            report.skipped[SKIP_DUPLICATE] = candidates - report.loaded

        conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                     "VALUES (NULL, 'ACTIVITY_SAMPLE_LOADED', 'USER_ACTIVITY', NULL, %s)",
                     (Jsonb({"via": "cli", "file": csv_path.name, **report.to_dict()}),))
    return report
