"""PostgreSQL connection settings from the environment (`.env` is loaded by the CLI and tests).

The password is never part of `repr()` or log messages.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import psycopg

APPLICATION_NAME = "datahub_ai"


class DbConfigError(Exception):
    """Required database settings are missing or invalid."""


@dataclass(frozen=True)
class DbSettings:
    host: str
    port: int
    dbname: str
    user: str
    password: str = field(repr=False)

    @classmethod
    def from_env(cls, dbname_var: str = "POSTGRES_DB") -> DbSettings:
        names = ("POSTGRES_HOST", "POSTGRES_PORT", dbname_var, "POSTGRES_USER", "POSTGRES_PASSWORD")
        missing = [n for n in names if not os.environ.get(n, "").strip()]
        if missing:
            raise DbConfigError(f"missing database settings: {', '.join(missing)} (copy .env.example to .env)")
        try:
            port = int(os.environ["POSTGRES_PORT"])
        except ValueError as e:
            raise DbConfigError("POSTGRES_PORT must be an integer") from e
        return cls(host=os.environ["POSTGRES_HOST"].strip(), port=port, dbname=os.environ[dbname_var].strip(),
                   user=os.environ["POSTGRES_USER"].strip(), password=os.environ["POSTGRES_PASSWORD"])

    def with_dbname(self, dbname: str) -> DbSettings:
        return replace(self, dbname=dbname)

    def describe(self) -> str:
        """Safe to print: no password."""
        return f"{self.user}@{self.host}:{self.port}/{self.dbname}"


def connect(settings: DbSettings, *, autocommit: bool = True) -> psycopg.Connection:
    """Open a connection. Autocommit by default: callers group writes in explicit `conn.transaction()` blocks."""
    return psycopg.connect(host=settings.host, port=settings.port, dbname=settings.dbname, user=settings.user,
                           password=settings.password, autocommit=autocommit, connect_timeout=5,
                           application_name=APPLICATION_NAME)
