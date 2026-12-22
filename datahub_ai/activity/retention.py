"""Retention for behaviour data (Phase 6, ADR-031, NFR9): delete events older than N days.

Run by the table owner from the CLI (`activity purge`); the API role has no DELETE grant. Each real purge writes an
ACTIVITY_PURGED audit row with the cutoff and the number of deleted events (never the events themselves).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

DEFAULT_RETENTION_DAYS = 365


@dataclass(frozen=True)
class PurgeReport:
    older_than_days: int
    cutoff: datetime
    events: int            # deleted, or (dry run) that would be deleted
    dry_run: bool

    def to_dict(self) -> dict:
        return {"olderThanDays": self.older_than_days, "cutoff": self.cutoff.isoformat(), "events": self.events,
                "dryRun": self.dry_run}


def purge_activity(conn: psycopg.Connection, older_than_days: int, *, dry_run: bool = False) -> PurgeReport:
    if older_than_days < 1:
        raise ValueError("--older-than-days must be at least 1")
    with conn.transaction():
        (cutoff,) = conn.execute("SELECT now() - make_interval(days => %s)", (older_than_days,)).fetchone()
        if dry_run:
            (n,) = conn.execute("SELECT count(*) FROM user_activity WHERE occurred_at < %s", (cutoff,)).fetchone()
        else:
            n = conn.execute("DELETE FROM user_activity WHERE occurred_at < %s", (cutoff,)).rowcount
            conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                         "VALUES (NULL, 'ACTIVITY_PURGED', 'USER_ACTIVITY', NULL, %s)",
                         (Jsonb({"via": "cli", "olderThanDays": older_than_days, "cutoff": cutoff.isoformat(),
                                 "deleted": n}),))
    return PurgeReport(older_than_days, cutoff, n, dry_run)
