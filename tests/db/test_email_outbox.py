"""The e-mail outbox and its sender job in PostgreSQL (migration 017, ADR-041).

A fake sender records messages, so these tests need no mail server; the last test talks to a running Mailpit
(`docker compose --profile mail up -d`) and is skipped when it is not there.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import psycopg
import pytest

from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.db import connect
from datahub_ai.hr import load_hr, read_hr_csv
from datahub_ai.notifications import (EmailOutcome, MailSettings, PermanentSendError, SmtpSender, TransientSendError,
                                      run_email_jobs)

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
SETTINGS = MailSettings()
SECRET_TEXT = "PROPOSED-DEFINITION-MUST-NOT-BE-EMAILED"
JUSTIFICATION = "JUSTIFICATION-MUST-NOT-BE-EMAILED"


class FakeSender:
    def __init__(self, error: Exception | None = None, delay: float = 0.0, during=None):
        self.sent: list[EmailMessage] = []
        self.error, self.delay, self.during = error, delay, during
        self.lock = threading.Lock()

    def send(self, message: EmailMessage) -> None:
        if self.delay:
            time.sleep(self.delay)
        if self.during:
            self.during()
        if self.error:
            raise self.error
        with self.lock:
            self.sent.append(message)


@pytest.fixture
def mail_db(db):
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12", cost=INSECURE_FAST_COST)
    load_hr(db, read_hr_csv(SAMPLE / "hr_employees.csv"))
    return db


def queue(db, column: str = "quantity", status: str = "PENDING_HOD_APPROVAL", hod: str = "U049") -> tuple[int, int]:
    """A request by jill.rhodes (U003) waiting for shawn.mckay (U049), and its queued e-mail."""
    values = json.dumps({"businessName": "Quantity", "businessDefinition": SECRET_TEXT, "sensitivity": "INTERNAL"})
    request_id = db.execute(
        "INSERT INTO change_requests (object_type, full_name, base_version, current_values, proposed_values, "
        "justification, status, requester_id, submitted_at, hod_user_id, hod_routing) "
        "VALUES ('COLUMN', %s, 1, %s, %s, %s, %s, 'U003', now(), %s, 'DEPARTMENT_HEAD') RETURNING request_id",
        (f"ecommerce_dev.sales.order_details.{column}", values, values, JUSTIFICATION, status, hod)).fetchone()[0]
    email_id = db.execute("INSERT INTO email_outbox (kind, change_request_id, recipient_user_id) "
                          "VALUES ('HOD_APPROVAL_REQUESTED', %s, %s) RETURNING email_id", (request_id, hod)).fetchone()[0]
    return request_id, email_id


def row(db, email_id: int) -> dict:
    cur = db.execute("SELECT status, attempts, last_error, claimed_at, finished_at, next_attempt_at > now() AS later "
                     "FROM email_outbox WHERE email_id = %s", (email_id,))
    return dict(zip([c.name for c in cur.description], cur.fetchone()))


def audits(db) -> list[tuple[str, dict]]:
    return db.execute("SELECT action, details FROM audit_logs WHERE entity_type = 'EMAIL' ORDER BY audit_id").fetchall()


def test_sends_once_to_the_hod_address_from_hr_without_the_proposed_text(mail_db):
    request_id, email_id = queue(mail_db)
    sender = FakeSender()
    report = run_email_jobs(mail_db, sender, SETTINGS)
    assert report.counts == {"SENT": 1} and report.ok
    [msg] = sender.sent
    assert msg["To"] == "shawn.mckay@datahub-demo.example.com"                 # hr_employees.email
    assert msg["Subject"] == f"DataHub AI: change request #{request_id} waits for your approval"
    body = msg.get_content()
    assert f"http://127.0.0.1:5173/requests/{request_id}" in body
    assert "jill.rhodes submitted" in body and "Hello Shawn Mckay," in body
    assert SECRET_TEXT not in msg.as_string() and JUSTIFICATION not in msg.as_string()
    r = row(mail_db, email_id)
    assert (r["status"], r["attempts"], r["finished_at"] is not None) == ("SENT", 1, True)
    [(action, details)] = audits(mail_db)
    assert action == "EMAIL_SENT" and details["recipientUserId"] == "U049" and "@" not in json.dumps(details)

    assert run_email_jobs(mail_db, sender, SETTINGS).results == []            # nothing left: sent exactly once
    assert len(sender.sent) == 1


def test_skips_the_email_when_the_request_no_longer_waits_for_this_hod(mail_db):
    _, withdrawn = queue(mail_db, "quantity", status="WITHDRAWN")
    sender = FakeSender()
    report = run_email_jobs(mail_db, sender, SETTINGS)
    assert [r.outcome for r in report.results] == [EmailOutcome.SKIPPED] and sender.sent == []
    assert row(mail_db, withdrawn)["last_error"] == "request is WITHDRAWN"


def test_retries_a_transient_error_with_backoff_then_gives_up(mail_db):
    _, email_id = queue(mail_db)
    sender = FakeSender(error=TransientSendError("connection refused"))
    report = run_email_jobs(mail_db, sender, SETTINGS)
    assert [r.outcome for r in report.results] == [EmailOutcome.RETRY_SCHEDULED]
    r = row(mail_db, email_id)
    assert (r["status"], r["attempts"], r["later"], r["claimed_at"]) == ("PENDING", 1, True, None)

    assert run_email_jobs(mail_db, sender, SETTINGS).results == []           # not due before the backoff ends
    mail_db.execute("UPDATE email_outbox SET next_attempt_at = now() WHERE email_id = %s", (email_id,))
    report = run_email_jobs(mail_db, sender, SETTINGS, max_attempts=2)        # attempt 2 of 2 fails for good
    assert [r.outcome for r in report.results] == [EmailOutcome.FAILED] and not report.ok
    r = row(mail_db, email_id)
    assert (r["status"], r["attempts"]) == ("FAILED", 2)
    assert [a for a, _ in audits(mail_db)] == ["EMAIL_RETRY_SCHEDULED", "EMAIL_FAILED"]


def test_a_permanent_error_fails_at_once(mail_db):
    _, email_id = queue(mail_db)
    report = run_email_jobs(mail_db, FakeSender(error=PermanentSendError("SMTP 554")), SETTINGS)
    assert [r.outcome for r in report.results] == [EmailOutcome.FAILED]
    assert (row(mail_db, email_id)["status"], row(mail_db, email_id)["attempts"]) == ("FAILED", 1)


def test_fails_without_sending_when_hr_has_no_address_or_the_hod_is_inactive(mail_db):
    _, no_address = queue(mail_db, "quantity")
    mail_db.execute("UPDATE hr_employees SET email = 'not-an-address' WHERE user_id = 'U049'")
    sender = FakeSender()
    run_email_jobs(mail_db, sender, SETTINGS)
    assert row(mail_db, no_address)["last_error"] == "no valid e-mail address for the recipient in the HR hierarchy"

    mail_db.execute("UPDATE hr_employees SET email = 'shawn.mckay@datahub-demo.example.com' WHERE user_id = 'U049'")
    mail_db.execute("UPDATE change_requests SET status = 'WITHDRAWN' WHERE status = 'PENDING_HOD_APPROVAL'")
    _, inactive = queue(mail_db, "unit_price")
    mail_db.execute("UPDATE users SET is_active = false WHERE user_id = 'U049'")
    run_email_jobs(mail_db, sender, SETTINGS)
    assert row(mail_db, inactive)["last_error"] == "the recipient's account is inactive"
    assert sender.sent == []


def test_reclaims_a_row_whose_worker_died_after_the_lease(mail_db):
    _, stuck = queue(mail_db, "quantity")
    mail_db.execute("UPDATE email_outbox SET status = 'SENDING', attempts = 1, claimed_at = now() - interval '11 minutes' "
                    "WHERE email_id = %s", (stuck,))
    sender = FakeSender()
    assert run_email_jobs(mail_db, sender, SETTINGS).counts == {"SENT": 1}
    assert (row(mail_db, stuck)["status"], row(mail_db, stuck)["attempts"]) == ("SENT", 2)

    # A fresh claim (another worker is sending right now) is left alone.
    mail_db.execute("UPDATE change_requests SET status = 'WITHDRAWN' WHERE status = 'PENDING_HOD_APPROVAL'")
    _, busy = queue(mail_db, "unit_price")
    mail_db.execute("UPDATE email_outbox SET status = 'SENDING', claimed_at = now() WHERE email_id = %s", (busy,))
    assert run_email_jobs(mail_db, sender, SETTINGS).results == []


def test_does_not_overwrite_a_row_another_worker_took_over_meanwhile(mail_db, pg_settings):
    _, email_id = queue(mail_db)

    def takeover():                                           # the lease "expired" and another worker re-claimed it
        with connect(pg_settings) as other:
            other.execute("UPDATE email_outbox SET claimed_at = clock_timestamp() + interval '1 second' "
                          "WHERE email_id = %s", (email_id,))
    report = run_email_jobs(mail_db, FakeSender(during=takeover), SETTINGS)
    assert [r.outcome for r in report.results] == [EmailOutcome.LEASE_LOST]
    assert row(mail_db, email_id)["status"] == "SENDING"       # left for the worker that owns it now
    assert audits(mail_db) == []


def test_two_workers_never_send_the_same_email(mail_db, pg_settings):
    columns = ["quantity", "unit_price", "discount_amount", "line_total"]
    for c in columns:
        queue(mail_db, c)                             # one open request per object, so one column each
    sender = FakeSender(delay=0.2)                    # slow SMTP: both workers are busy at the same time

    def worker():
        with connect(pg_settings) as conn:
            run_email_jobs(conn, sender, SETTINGS)
    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    subjects = sorted(m["Subject"] for m in sender.sent)
    assert len(subjects) == len(columns) == len(set(subjects))
    assert mail_db.execute("SELECT count(*) FROM email_outbox WHERE status = 'SENT'").fetchone()[0] == len(columns)


def test_one_email_of_a_kind_per_request(mail_db):
    request_id, _ = queue(mail_db)
    with pytest.raises(psycopg.errors.UniqueViolation):
        mail_db.execute("INSERT INTO email_outbox (kind, change_request_id, recipient_user_id) "
                        "VALUES ('HOD_APPROVAL_REQUESTED', %s, 'U049')", (request_id,))


def _mailpit_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 1025), timeout=0.5):
            return True
    except OSError:
        return False


@pytest.mark.skipif(not _mailpit_up(), reason="Mailpit is not running (docker compose --profile mail up -d)")
def test_delivers_to_a_running_mailpit(mail_db):
    request_id, _ = queue(mail_db)
    report = run_email_jobs(mail_db, SmtpSender(SETTINGS), SETTINGS)
    assert report.counts == {"SENT": 1}
    subject = f"DataHub AI: change request #{request_id} waits for your approval"
    query = urllib.request.quote(f'subject:"{subject}" to:shawn.mckay@datahub-demo.example.com')
    with urllib.request.urlopen(f"http://127.0.0.1:8025/api/v1/search?query={query}", timeout=5) as res:
        found = json.load(res)
    assert found["messages_count"] >= 1
    assert found["messages"][0]["Subject"] == subject
