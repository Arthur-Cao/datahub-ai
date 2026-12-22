"""Governed definitions: the master copy of business metadata (ADR-018).

Definitions come from a validated data dictionary (or, from Phase 5, approved UI input) and are the
*desired state*. Unity Catalog comments are the publish *target*. Nothing in the sync pipeline
writes to these tables.

Import semantics (one transaction per import):
* a row whose values differ from the stored definition is UPDATED and its `version` incremented;
* an identical row is UNCHANGED (no write, version kept) -- re-importing the same file is a no-op;
* objects not in the file are left untouched, so a partial template changes only what it lists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from datahub_ai.db.serving import refresh_catalog_search
from datahub_ai.ingestion.validator import Change

Source = Literal["BASELINE_IMPORT", "UPLOAD", "UI"]
ImportAction = Literal["INSERTED", "UPDATED", "UNCHANGED"]

_TABLE_FIELDS = ("business_name", "business_definition", "data_domain", "data_owner", "sensitivity")
_COLUMN_FIELDS = ("business_name", "business_definition", "sensitivity")


@dataclass(frozen=True)
class ImportItem:
    object_type: str
    full_name: str
    action: ImportAction
    version: int


@dataclass
class ImportReport:
    run_id: int
    file_name: str
    source: Source
    items: list[ImportItem] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in self.items:
            out[i.action] = out.get(i.action, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {"run_id": self.run_id, "file": self.file_name, "source": self.source, "counts": self.counts,
                "items": [{"object_type": i.object_type, "object": i.full_name, "action": i.action,
                           "version": i.version} for i in self.items]}


def _values(c: Change) -> dict[str, str | None]:
    v = {"business_name": c.business_name, "business_definition": c.new_comment, "sensitivity": c.sensitivity}
    if c.object_type == "TABLE":
        v |= {"data_domain": c.data_domain, "data_owner": c.data_owner}
    return v


def _upsert(conn: psycopg.Connection, c: Change, source: Source, run_id: int) -> ImportItem:
    is_table = c.object_type == "TABLE"
    fields = _TABLE_FIELDS if is_table else _COLUMN_FIELDS
    values = _values(c)
    if any(values[f] is None for f in fields):
        raise ValueError(f"{c.full_name}: business attributes are missing (was the row validated?)")

    # Fixed SQL text per object type; every value is a bound parameter.
    if is_table:
        select = ("SELECT version, business_name, business_definition, data_domain, data_owner, sensitivity "
                  "FROM table_definitions WHERE full_name = %s FOR UPDATE")
    else:
        select = ("SELECT version, business_name, business_definition, sensitivity "
                  "FROM column_definitions WHERE full_name = %s FOR UPDATE")
    row = conn.execute(select, (c.full_name,)).fetchone()

    if row is None:
        if is_table:
            conn.execute(
                "INSERT INTO table_definitions (full_name, catalog_name, schema_name, table_name, business_name, "
                "business_definition, data_domain, data_owner, sensitivity, source, last_import_run_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (c.full_name, c.catalog, c.schema, c.table, values["business_name"], values["business_definition"],
                 values["data_domain"], values["data_owner"], values["sensitivity"], source, run_id))
        else:
            conn.execute(
                "INSERT INTO column_definitions (full_name, catalog_name, schema_name, table_name, column_name, "
                "business_name, business_definition, sensitivity, source, last_import_run_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (c.full_name, c.catalog, c.schema, c.table, c.column, values["business_name"],
                 values["business_definition"], values["sensitivity"], source, run_id))
        return ImportItem(c.object_type, c.full_name, "INSERTED", 1)

    version, *current = row
    if tuple(current) == tuple(values[f] for f in fields):
        return ImportItem(c.object_type, c.full_name, "UNCHANGED", version)

    if is_table:
        conn.execute(
            "UPDATE table_definitions SET business_name = %s, business_definition = %s, data_domain = %s, "
            "data_owner = %s, sensitivity = %s, source = %s, version = version + 1, updated_at = now(), "
            "last_import_run_id = %s WHERE full_name = %s",
            (values["business_name"], values["business_definition"], values["data_domain"], values["data_owner"],
             values["sensitivity"], source, run_id, c.full_name))
    else:
        conn.execute(
            "UPDATE column_definitions SET business_name = %s, business_definition = %s, sensitivity = %s, "
            "source = %s, version = version + 1, updated_at = now(), last_import_run_id = %s WHERE full_name = %s",
            (values["business_name"], values["business_definition"], values["sensitivity"], source, run_id,
             c.full_name))
    return ImportItem(c.object_type, c.full_name, "UPDATED", version + 1)


def import_definitions(conn: psycopg.Connection, changes: list[Change], *, file_name: str,
                       source: Source = "BASELINE_IMPORT") -> ImportReport:
    """Store validated rows as governed definitions, atomically (all rows or none)."""
    with conn.transaction():
        run_id = conn.execute(
            "INSERT INTO definition_import_runs (file_name, source, status) VALUES (%s, %s, 'SUCCEEDED') "
            "RETURNING run_id", (file_name, source)).fetchone()[0]
        report = ImportReport(run_id, file_name, source)
        for c in changes:
            report.items.append(_upsert(conn, c, source, run_id))
        conn.execute("UPDATE definition_import_runs SET counts = %s WHERE run_id = %s",
                     (Jsonb(report.counts), run_id))
        if any(i.action != "UNCHANGED" for i in report.items):
            refresh_catalog_search(conn)     # the search view changes in the same commit
    return report


def record_rejected_import(conn: psycopg.Connection, *, file_name: str, error_count: int,
                           source: Source = "BASELINE_IMPORT") -> int:
    """Log a file that failed validation; no definition is written."""
    with conn.transaction():
        return conn.execute(
            "INSERT INTO definition_import_runs (file_name, source, status, error_count) "
            "VALUES (%s, %s, 'REJECTED', %s) RETURNING run_id", (file_name, source, error_count)).fetchone()[0]
