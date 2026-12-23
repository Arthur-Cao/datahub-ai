"""Send the e-mails queued in `email_outbox` (Phase 10b, ADR-041).

The API queues a HOD_APPROVAL_REQUESTED row in the transaction that submits a change request. `run_email_jobs`:

1. **Claim** one due row per short transaction (``FOR UPDATE SKIP LOCKED``: two workers never take the same row),
   re-check that the request still waits for this head of department (otherwise SKIPPED: no stale e-mail), read the
   address from the HR hierarchy, mark the row SENDING with a fresh ``claimed_at`` and COMMIT.
2. **Send** with no transaction open: the SMTP call may be slow, and no row lock is held while it runs.
3. **Record** the outcome in a second short transaction, but only if the row is still ours (same ``claimed_at``):
   SENT; a transient error goes back to PENDING with exponential backoff; FAILED after `max_attempts` or on a
   permanent error. Every outcome is audited with the recipient's user id, never the address.

A worker that dies between 1 and 3 leaves the row SENDING. After `lease` it is due again, so the e-mail may be sent
twice in that rare case (at-least-once delivery) but is never lost.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from datahub_ai.notifications.config import MailSettings
from datahub_ai.notifications.message import HodEmail, InvalidAddressError, build_hod_email
from datahub_ai.notifications.smtp import PermanentSendError, Sender, TransientSendError

log = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_BACKOFF = timedelta(seconds=30)
DEFAULT_LEASE = timedelta(minutes=10)


class EmailOutcome(StrEnum):
    SENT = "SENT"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"     # transient error; the row is PENDING again
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"                     # the request no longer waits for this head of department
    LEASE_LOST = "LEASE_LOST"               # sent, but another worker re-claimed the row meanwhile; not recorded


_AUDIT_ACTION = {EmailOutcome.SENT: "EMAIL_SENT", EmailOutcome.RETRY_SCHEDULED: "EMAIL_RETRY_SCHEDULED",
                 EmailOutcome.FAILED: "EMAIL_FAILED", EmailOutcome.SKIPPED: "EMAIL_SKIPPED"}


@dataclass(frozen=True)
class EmailResult:
    email_id: int
    change_request_id: int
    recipient_user_id: str
    outcome: EmailOutcome
    attempts: int
    error: str | None = None


@dataclass
class EmailReport:
    results: list[EmailResult] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(r.outcome.value for r in self.results))

    @property
    def ok(self) -> bool:
        return not any(r.outcome is EmailOutcome.FAILED for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "counts": self.counts, "emails": [
            {"email_id": r.email_id, "change_request_id": r.change_request_id, "recipient_user_id": r.recipient_user_id,
             "outcome": r.outcome.value, "attempts": r.attempts, "error": r.error} for r in self.results]}


@dataclass(frozen=True)
class _Claim:
    email_id: int
    request_id: int
    recipient: str
    attempts: int
    claimed_at: Any
    message: Any


def run_email_jobs(conn: psycopg.Connection, sender: Sender, settings: MailSettings, *, limit: int = 100,
                   max_attempts: int = DEFAULT_MAX_ATTEMPTS, base_backoff: timedelta = DEFAULT_BASE_BACKOFF,
                   lease: timedelta = DEFAULT_LEASE) -> EmailReport:
    """Send up to `limit` due e-mails. `conn` must be in autocommit mode."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    report = EmailReport()
    while len(report.results) < limit:
        claimed = _claim(conn, settings, lease)
        if claimed is None:
            break
        if isinstance(claimed, EmailResult):            # finished while claiming (SKIPPED / FAILED)
            result = claimed
        else:
            result = _send_and_record(conn, sender, claimed, max_attempts=max_attempts, base_backoff=base_backoff)
        report.results.append(result)
        level = logging.WARNING if result.outcome is EmailOutcome.FAILED else logging.INFO
        log.log(level, "e-mail %d for request %d: %s%s", result.email_id, result.change_request_id,
                result.outcome.value, f" ({result.error})" if result.error else "")
    return report


def _claim(conn: psycopg.Connection, settings: MailSettings, lease: timedelta) -> _Claim | EmailResult | None:
    with conn.transaction():
        row = conn.execute(
            "SELECT email_id, change_request_id, recipient_user_id, attempts FROM email_outbox "
            "WHERE (status = 'PENDING' AND next_attempt_at <= now()) "
            "   OR (status = 'SENDING' AND claimed_at <= now() - %s) "
            "ORDER BY next_attempt_at, email_id LIMIT 1 FOR UPDATE SKIP LOCKED", (lease,)).fetchone()
        if row is None:
            return None
        email_id, request_id, recipient, attempts = row
        info = conn.execute(
            "SELECT r.status, r.hod_user_id, r.object_type, r.full_name, ru.username, h.full_name, h.email, hu.is_active "
            "FROM change_requests r JOIN users ru ON ru.user_id = r.requester_id "
            "JOIN users hu ON hu.user_id = %s LEFT JOIN hr_employees h ON h.user_id = %s "
            "WHERE r.request_id = %s", (recipient, recipient, request_id)).fetchone()
        status, hod, object_type, full_name, requester, name, address, active = info
        if status != "PENDING_HOD_APPROVAL" or hod != recipient:
            return _finish(conn, email_id, request_id, recipient, attempts, EmailOutcome.SKIPPED,
                           f"request is {status}" if hod == recipient else "request has another head of department")
        if not active:
            return _finish(conn, email_id, request_id, recipient, attempts, EmailOutcome.FAILED,
                           "the recipient's account is inactive")
        try:
            message = build_hod_email(HodEmail(request_id, object_type, full_name, requester, name or requester,
                                               address or ""),
                                      mail_from=settings.mail_from, app_base_url=settings.app_base_url)
        except InvalidAddressError:
            return _finish(conn, email_id, request_id, recipient, attempts, EmailOutcome.FAILED,
                           "no valid e-mail address for the recipient in the HR hierarchy")
        attempts += 1
        claimed_at = conn.execute(
            "UPDATE email_outbox SET status = 'SENDING', attempts = %s, claimed_at = clock_timestamp() "
            "WHERE email_id = %s RETURNING claimed_at", (attempts, email_id)).fetchone()[0]
    return _Claim(email_id, request_id, recipient, attempts, claimed_at, message)


def _send_and_record(conn: psycopg.Connection, sender: Sender, c: _Claim, *, max_attempts: int,
                     base_backoff: timedelta) -> EmailResult:
    error: str | None = None
    try:
        sender.send(c.message)                          # no transaction open: no lock held during network I/O
        outcome = EmailOutcome.SENT
    except TransientSendError as e:
        outcome = EmailOutcome.FAILED if c.attempts >= max_attempts else EmailOutcome.RETRY_SCHEDULED
        error = f"transient error (attempt {c.attempts}/{max_attempts}): {e}"
    except PermanentSendError as e:
        outcome, error = EmailOutcome.FAILED, str(e)
    except Exception as e:  # noqa: BLE001 -- one bad e-mail must not stop the batch; the error is recorded
        outcome, error = EmailOutcome.FAILED, f"{type(e).__name__}: {e}"
    with conn.transaction():
        mine = conn.execute("SELECT 1 FROM email_outbox WHERE email_id = %s AND status = 'SENDING' "
                            "AND claimed_at = %s FOR UPDATE", (c.email_id, c.claimed_at)).fetchone()
        if mine is None:                                # the lease expired and another worker took over
            return EmailResult(c.email_id, c.request_id, c.recipient, EmailOutcome.LEASE_LOST, c.attempts, error)
        if outcome is EmailOutcome.RETRY_SCHEDULED:
            conn.execute("UPDATE email_outbox SET status = 'PENDING', claimed_at = NULL, last_error = %s, "
                         "next_attempt_at = now() + %s WHERE email_id = %s",
                         (error[:1000], base_backoff * 2 ** (c.attempts - 1), c.email_id))
            _audit(conn, outcome, c.email_id, c.request_id, c.recipient, c.attempts, error)
            return EmailResult(c.email_id, c.request_id, c.recipient, outcome, c.attempts, error)
        return _finish(conn, c.email_id, c.request_id, c.recipient, c.attempts, outcome, error)


def _finish(conn: psycopg.Connection, email_id: int, request_id: int, recipient: str, attempts: int,
            outcome: EmailOutcome, error: str | None) -> EmailResult:
    conn.execute("UPDATE email_outbox SET status = %s, attempts = %s, last_error = %s, finished_at = now() "
                 "WHERE email_id = %s", (outcome.value, attempts, error[:1000] if error else None, email_id))
    _audit(conn, outcome, email_id, request_id, recipient, attempts, error)
    return EmailResult(email_id, request_id, recipient, outcome, attempts, error)


def _audit(conn: psycopg.Connection, outcome: EmailOutcome, email_id: int, request_id: int, recipient: str,
           attempts: int, error: str | None) -> None:
    details: dict[str, Any] = {"via": "batch", "kind": "HOD_APPROVAL_REQUESTED", "changeRequestId": request_id,
                               "recipientUserId": recipient, "attempts": attempts}
    if error:
        details["error"] = error
    conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                 "VALUES (NULL, %s, 'EMAIL', %s, %s)", (_AUDIT_ACTION[outcome], str(email_id), Jsonb(details)))
