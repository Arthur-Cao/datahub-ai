"""HR hierarchy (Phase 10a, ADR-040): load a snapshot of the HR system into `hr_employees`.

Simulated: the "HR system" is sample_data/hr_employees.csv. A real deployment would load the HR feed the same way.
The whole table is replaced in one transaction, so readers see the old or the new hierarchy, never a mix. The file is
validated before anything is written: unique ids, known managers, exactly one root, no reporting cycles.
Change requests keep the HOD resolved when they were submitted, so replacing the hierarchy never moves them.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

COLUMNS = ("employee_id", "user_id", "full_name", "email", "department", "job_title", "reports_to",
           "is_department_head")


@dataclass(frozen=True)
class HrLoadReport:
    employees: int
    department_heads: int
    without_account: int

    def to_dict(self) -> dict:
        return {"employees": self.employees, "department_heads": self.department_heads,
                "without_account": self.without_account}


def _bool(value: str, where: str) -> bool:
    if value in ("True", "true", "1"):
        return True
    if value in ("False", "false", "0"):
        return False
    raise ValueError(f"{where}: is_department_head must be True or False, got {value!r}")


def read_hr_csv(path: Path) -> list[dict]:
    """Read and validate the HR file. Raises ValueError with the row number of the first problem."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = set(COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name}: missing columns {sorted(missing)}")
        rows = []
        for i, raw in enumerate(reader, start=2):
            where = f"{path.name} row {i}"
            row = {k: (raw[k] or "").strip() for k in COLUMNS}
            if not row["employee_id"] or not row["full_name"] or not row["email"]:
                raise ValueError(f"{where}: employee_id, full_name and email are required")
            rows.append({**row, "user_id": row["user_id"] or None, "reports_to": row["reports_to"] or None,
                         "is_department_head": _bool(row["is_department_head"], where)})
    _validate_hierarchy(rows, path.name)
    return rows


def _validate_hierarchy(rows: list[dict], name: str) -> None:
    ids = [r["employee_id"] for r in rows]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"{name}: duplicate employee_id {sorted(duplicates)}")
    accounts = [r["user_id"] for r in rows if r["user_id"]]
    if len(accounts) != len(set(accounts)):
        raise ValueError(f"{name}: a user_id belongs to more than one employee")
    known = set(ids)
    unknown = sorted({r["reports_to"] for r in rows if r["reports_to"] and r["reports_to"] not in known})
    if unknown:
        raise ValueError(f"{name}: reports_to refers to unknown employees {unknown}")
    roots = [r["employee_id"] for r in rows if r["reports_to"] is None]
    if len(roots) != 1:
        raise ValueError(f"{name}: the hierarchy must have exactly one root (no reports_to), found {roots}")
    manager = {r["employee_id"]: r["reports_to"] for r in rows}
    for start in ids:
        seen, current = set(), start
        while current is not None:
            if current in seen:
                raise ValueError(f"{name}: reporting cycle involving {current}")
            seen.add(current)
            current = manager[current]


def load_hr(conn: psycopg.Connection, rows: list[dict]) -> HrLoadReport:
    """Replace the hierarchy with `rows` (already validated by read_hr_csv) in one transaction, audited."""
    with conn.transaction():
        conn.execute("DELETE FROM hr_employees")
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO hr_employees (employee_id, user_id, full_name, email, department, job_title, reports_to, "
                "is_department_head) VALUES (%(employee_id)s, %(user_id)s, %(full_name)s, %(email)s, %(department)s, "
                "%(job_title)s, %(reports_to)s, %(is_department_head)s)", rows)
        report = HrLoadReport(employees=len(rows), department_heads=sum(r["is_department_head"] for r in rows),
                              without_account=sum(r["user_id"] is None for r in rows))
        conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                     "VALUES (NULL, 'HR_HIERARCHY_LOADED', 'HR', 'hr_employees', %s)",
                     (Jsonb({"via": "cli", **report.to_dict()}),))
    return report
