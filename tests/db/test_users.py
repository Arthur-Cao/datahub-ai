"""User accounts in PostgreSQL: loading, passwords, sessions revoked on reset, and the append-only audit log."""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv, set_password, verify_password
from datahub_ai.db import WORKFLOW_GROUP

pytestmark = pytest.mark.integration

USERS_CSV = Path(__file__).resolve().parents[2] / "sample_data" / "users.csv"
PASSWORD = "pytest-demo-password-1"


@pytest.fixture
def users():
    return read_users_csv(USERS_CSV)


def _load(db, users, **kw):
    return load_users(db, users, initial_password=PASSWORD, cost=INSECURE_FAST_COST, **kw)


def test_csv_roles_are_mapped_to_codes(users):
    roles = {}
    for u in users:
        roles[u["role"]] = roles.get(u["role"], 0) + 1
    assert roles == {"BUSINESS_USER": 32, "DATA_ENGINEER": 8, "DATA_GOVERNANCE_OFFICER": 6, "ADMINISTRATOR": 4}


def test_load_creates_users_with_hashed_passwords_and_is_idempotent(db, users):
    assert _load(db, users).to_dict() == {"created": 50, "updated": 0, "unchanged": 0}
    hashes = [h for (h,) in db.execute("SELECT password_hash FROM users").fetchall()]
    assert all(h.startswith("scrypt$") and PASSWORD not in h for h in hashes)
    assert len(set(hashes)) == 50                     # same password, different salts
    assert _load(db, users).to_dict() == {"created": 0, "updated": 0, "unchanged": 50}
    assert db.execute("SELECT count(*) FROM audit_logs WHERE action = 'USER_CREATED'").fetchone()[0] == 50


def test_reload_keeps_passwords_unless_reset(db, users):
    _load(db, users)
    set_password(db, "jill.rhodes", "my-own-password-1", INSECURE_FAST_COST)
    changed = [dict(u, department="Finance") if u["username"] == "jill.rhodes" else u for u in users]
    assert _load(db, changed).to_dict() == {"created": 0, "updated": 1, "unchanged": 49}
    (h,) = db.execute("SELECT password_hash FROM users WHERE username = 'jill.rhodes'").fetchone()
    assert verify_password("my-own-password-1", h)
    _load(db, changed, reset_passwords=True)
    (h,) = db.execute("SELECT password_hash FROM users WHERE username = 'jill.rhodes'").fetchone()
    assert verify_password(PASSWORD, h)


def test_set_password_clears_lockout_and_revokes_sessions(db, users):
    _load(db, users)
    db.execute("UPDATE users SET failed_login_count = 3, locked_until = now() + interval '10 minutes' "
               "WHERE user_id = 'U003'")
    db.execute("INSERT INTO user_sessions (token_hash, user_id, expires_at) "
               "VALUES (sha256('t'::bytea), 'U003', now() + interval '1 hour')")
    set_password(db, "jill.rhodes", "a-new-password-2", INSECURE_FAST_COST)
    row = db.execute("SELECT failed_login_count, locked_until FROM users WHERE user_id = 'U003'").fetchone()
    assert row == (0, None)
    assert db.execute("SELECT revoked_at IS NOT NULL FROM user_sessions WHERE user_id = 'U003'").fetchone()[0]
    assert db.execute("SELECT count(*) FROM audit_logs WHERE action = 'PASSWORD_SET' AND entity_id = 'U003'"
                      ).fetchone()[0] == 1


def test_set_password_validates_before_writing(db, users):
    _load(db, users)
    with pytest.raises(ValueError, match="at least 12"):
        set_password(db, "jill.rhodes", "short")
    with pytest.raises(LookupError, match="unknown user"):
        set_password(db, "nobody.here", "long-enough-password", INSECURE_FAST_COST)


def test_audit_log_is_append_only(db, users):
    _load(db, users[:1])
    for statement in ("UPDATE audit_logs SET action = 'TAMPERED'", "DELETE FROM audit_logs", "TRUNCATE audit_logs"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="append-only"):
            db.execute(statement)


def test_workflow_group_has_only_narrow_grants(db):
    def privileges(table: str) -> set[str]:
        return {p for (p,) in db.execute(
            "SELECT privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = %s AND table_name = %s", (WORKFLOW_GROUP, table)).fetchall()}

    assert privileges("users") == set()                                  # column-level grants only, see below
    assert privileges("user_sessions") == {"SELECT", "INSERT"}
    assert privileges("audit_logs") == {"INSERT", "SELECT"}         # SELECT since 010 (audit endpoint); never UPDATE
    readable = {c for (c,) in db.execute(
        "SELECT column_name FROM information_schema.column_privileges "
        "WHERE grantee = %s AND table_name = 'users' AND privilege_type = 'SELECT'", (WORKFLOW_GROUP,)).fetchall()}
    assert "email" not in readable and "password_hash" in readable
    writable = {c for (c,) in db.execute(
        "SELECT column_name FROM information_schema.column_privileges "
        "WHERE grantee = %s AND table_name = 'users' AND privilege_type = 'UPDATE'", (WORKFLOW_GROUP,)).fetchall()}
    assert writable == {"failed_login_count", "locked_until", "last_login_at",
                        "decisions_seen_at"}                         # read cursor of decision notifications (018)
