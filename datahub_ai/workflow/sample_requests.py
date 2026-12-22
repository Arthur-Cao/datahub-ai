"""Load the open requests (DRAFT, PENDING_APPROVAL) of sample_data/approval_requests.csv as change requests.

Closed sample requests (APPROVED, PUBLISHED, ...) are not loaded: they claim changes that are not in the governed
definitions, so loading them would make the data contradict itself. Each loaded request is based on the CURRENT
governed definition (base_version) and proposes the sample's text as the new business definition.

Rules applied (rows that break them are skipped and reported, never loaded half-way):
  * requester and object must exist, and the object must have a governed definition;
  * a Business User cannot propose changes to a RESTRICTED column (ADR-028);
  * at most one pending request per object; the proposal must change the definition;
  * idempotent: a row whose request id (external_ref, e.g. CR-0002) is already loaded is skipped.
The JSON shapes match the API (api/src/workflow/values.ts).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

OPEN_STATUSES = ("DRAFT", "PENDING_APPROVAL")


@dataclass
class SampleLoadReport:
    loaded: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)     # (request id, reason)

    def to_dict(self) -> dict:
        return {"loaded": len(self.loaded), "skipped": len(self.skipped)}


def _current(conn: psycopg.Connection, object_type: str, full_name: str) -> tuple[int, dict] | None:
    if object_type == "TABLE":
        row = conn.execute("SELECT version, business_name, business_definition, sensitivity, data_domain, data_owner "
                           "FROM table_definitions WHERE full_name = %s", (full_name,)).fetchone()
        if row is None:
            return None
        return row[0], {"businessName": row[1], "businessDefinition": row[2], "sensitivity": row[3],
                        "dataDomain": row[4], "dataOwner": row[5]}
    row = conn.execute("SELECT version, business_name, business_definition, sensitivity "
                       "FROM column_definitions WHERE full_name = %s", (full_name,)).fetchone()
    if row is None:
        return None
    return row[0], {"businessName": row[1], "businessDefinition": row[2], "sensitivity": row[3]}


def _skip_reason(conn: psycopg.Connection, row: dict, object_type: str, full_name: str,
                 current: tuple[int, dict] | None) -> str | None:
    if conn.execute("SELECT 1 FROM change_requests WHERE external_ref = %s", (row["request_id"],)).fetchone():
        return "already loaded"
    requester = conn.execute("SELECT role FROM users WHERE user_id = %s", (row["requester_id"],)).fetchone()
    if requester is None:
        return f"unknown requester {row['requester_id']} (run `users load` first)"
    if current is None:
        return f"{full_name} has no governed definition"
    if object_type == "COLUMN" and current[1]["sensitivity"] == "RESTRICTED" and requester[0] == "BUSINESS_USER":
        return "a Business User cannot propose changes to a RESTRICTED column"
    if current[1]["businessDefinition"] == row["proposed_definition"].strip():
        return "the proposal does not change the definition"
    if row["request_status"] == "PENDING_APPROVAL" and conn.execute(
            "SELECT 1 FROM change_requests WHERE full_name = %s AND status = 'PENDING_APPROVAL'",
            (full_name,)).fetchone():
        return "another request for this object is already pending"
    return None


def load_sample_requests(conn: psycopg.Connection, csv_path: Path) -> SampleLoadReport:
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["request_status"] in OPEN_STATUSES]
    report = SampleLoadReport()
    with conn.transaction():
        for row in rows:
            parts = [row["catalog_name"], row["schema_name"], row["table_name"]]
            object_type = "COLUMN" if row["column_name"] else "TABLE"
            if row["column_name"]:
                parts.append(row["column_name"])
            full_name = ".".join(parts)
            current = _current(conn, object_type, full_name)
            reason = _skip_reason(conn, row, object_type, full_name, current)
            if reason:
                report.skipped.append((row["request_id"], reason))
                continue
            version, values = current
            proposed = {**values, "businessDefinition": row["proposed_definition"].strip()}
            pending = row["request_status"] == "PENDING_APPROVAL"
            submitted_at = datetime.fromisoformat(row["submitted_at"].replace("Z", "+00:00")) if pending else None
            (request_id,) = conn.execute(
                "INSERT INTO change_requests (object_type, full_name, base_version, current_values, proposed_values, "
                "justification, status, requester_id, external_ref, submitted_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING request_id",
                (object_type, full_name, version, Jsonb(values), Jsonb(proposed),
                 f"Loaded from sample data ({row['request_id']}).", row["request_status"], row["requester_id"],
                 row["request_id"], submitted_at)).fetchone()
            note = f"loaded from sample data {row['request_id']}"
            conn.execute("INSERT INTO approval_history (request_id, from_status, to_status, actor_user_id, comment) "
                         "VALUES (%s, NULL, 'DRAFT', %s, %s)", (request_id, row["requester_id"], note))
            if pending:
                conn.execute("INSERT INTO approval_history (request_id, from_status, to_status, actor_user_id, "
                             "comment, occurred_at) VALUES (%s, 'DRAFT', 'PENDING_APPROVAL', %s, %s, %s)",
                             (request_id, row["requester_id"], note, submitted_at))
            conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                         "VALUES (NULL, 'SAMPLE_REQUEST_LOADED', 'CHANGE_REQUEST', %s, %s)",
                         (str(request_id), Jsonb({"via": "cli", "externalRef": row["request_id"],
                                                  "fullName": full_name})))
            report.loaded.append(row["request_id"])
    return report
