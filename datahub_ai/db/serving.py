"""Serving-layer maintenance: the search view and the API's least-privilege login role."""

from __future__ import annotations

import re

import psycopg
from psycopg import sql

READONLY_GROUP = "datahub_readonly"          # created by migration 007: SELECT on the serving views
WORKFLOW_GROUP = "datahub_workflow"          # created by migration 009: narrow writes (sessions, audit, lockout)
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MIN_PASSWORD_LENGTH = 16


def refresh_catalog_search(conn: psycopg.Connection) -> None:
    """Rebuild the `catalog_search` materialized view.

    CONCURRENTLY lets API readers keep reading the previous content during the refresh. Call it inside the
    writer's transaction, so the view changes exactly when the data it is built from is committed.
    """
    conn.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY catalog_search")


def ensure_api_role(conn: psycopg.Connection, *, user: str, password: str, dbname: str, owner: str) -> bool:
    """Create or update the API's LOGIN role as a member of the read-only and workflow groups.
    Returns True if created.

    The role name is validated and passed as an identifier, the password as a literal (DDL cannot take bind
    parameters); neither is ever printed.
    """
    if not _ROLE_NAME.match(user):
        raise ValueError(f"invalid role name {user!r}")
    if user in (owner, READONLY_GROUP, WORKFLOW_GROUP):
        raise ValueError("the API role must differ from the database owner and the group roles")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"the API password must be at least {MIN_PASSWORD_LENGTH} characters")
    with conn.transaction():
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,)).fetchone() is not None
        verb = "ALTER" if exists else "CREATE"
        # INHERIT: the login role automatically uses the groups' grants, and nothing else.
        conn.execute(sql.SQL(verb + " ROLE {} WITH LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}")
                     .format(sql.Identifier(user), sql.Literal(password)))
        for group in (READONLY_GROUP, WORKFLOW_GROUP):
            conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(user)))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(dbname),
                                                                          sql.Identifier(user)))
    return not exists
