"""User accounts: load the synthetic users and set passwords (CLI only; the API never creates users).

Every change is written to `audit_logs` in the same transaction as the change itself.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .passwords import DEFAULT_COST, ScryptCost, hash_password

ROLE_CODES = {
    "Business User": "BUSINESS_USER",
    "Data Engineer": "DATA_ENGINEER",
    "Data Governance Officer": "DATA_GOVERNANCE_OFFICER",
    "Administrator": "ADMINISTRATOR",
}


@dataclass
class LoadReport:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"created": len(self.created), "updated": len(self.updated), "unchanged": len(self.unchanged)}


def read_users_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    users = []
    for i, row in enumerate(rows, start=2):
        role = ROLE_CODES.get(row.get("role", ""))
        if role is None:
            raise ValueError(f"{path.name} row {i}: unknown role {row.get('role')!r}")
        users.append({"user_id": row["user_id"], "username": row["username"], "department": row["department"],
                      "role": role, "email": row["email"]})
    return users


def _audit(conn: psycopg.Connection, action: str, user_id: str, details: dict) -> None:
    conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                 "VALUES (NULL, %s, 'USER', %s, %s)", (action, user_id, Jsonb({"via": "cli", **details})))


def load_users(conn: psycopg.Connection, users: list[dict], *, initial_password: str,
               cost: ScryptCost = DEFAULT_COST, reset_passwords: bool = False) -> LoadReport:
    """Upsert users by `user_id`. New users get `initial_password`; existing passwords are kept unless
    `reset_passwords`. Each user gets its own salt, so equal passwords still produce different hashes."""
    report = LoadReport()
    with conn.transaction():
        for u in users:
            row = conn.execute("SELECT username, department, role, email FROM users WHERE user_id = %s",
                               (u["user_id"],)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO users (user_id, username, department, role, email, password_hash) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (u["user_id"], u["username"], u["department"], u["role"], u["email"],
                     hash_password(initial_password, cost)))
                _audit(conn, "USER_CREATED", u["user_id"], {"role": u["role"]})
                report.created.append(u["username"])
                continue
            changed = row != (u["username"], u["department"], u["role"], u["email"])
            if changed:
                conn.execute("UPDATE users SET username = %s, department = %s, role = %s, email = %s, "
                             "updated_at = now() WHERE user_id = %s",
                             (u["username"], u["department"], u["role"], u["email"], u["user_id"]))
                _audit(conn, "USER_UPDATED", u["user_id"], {"role": u["role"]})
            if reset_passwords:
                _set_hash(conn, u["user_id"], hash_password(initial_password, cost))
            (report.updated if changed or reset_passwords else report.unchanged).append(u["username"])
    return report


def _set_hash(conn: psycopg.Connection, user_id: str, password_hash: str) -> None:
    # A new password also clears any lockout and ends every existing session of the user.
    conn.execute("UPDATE users SET password_hash = %s, failed_login_count = 0, locked_until = NULL, "
                 "updated_at = now() WHERE user_id = %s", (password_hash, user_id))
    conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
                 (user_id,))
    _audit(conn, "PASSWORD_SET", user_id, {})


def set_password(conn: psycopg.Connection, username: str, password: str,
                 cost: ScryptCost = DEFAULT_COST) -> None:
    password_hash = hash_password(password, cost)      # validates the policy before touching the database
    with conn.transaction():
        row = conn.execute("SELECT user_id FROM users WHERE username = %s", (username,)).fetchone()
        if row is None:
            raise LookupError(f"unknown user {username!r}")
        _set_hash(conn, row[0], password_hash)
