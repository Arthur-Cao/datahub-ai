"""E-mail notifications through a transactional outbox (Phase 10b, ADR-041)."""

from datahub_ai.notifications.config import EmailConfigError, MailSettings
from datahub_ai.notifications.message import HodEmail, InvalidAddressError, build_hod_email
from datahub_ai.notifications.outbox import EmailOutcome, EmailReport, EmailResult, run_email_jobs
from datahub_ai.notifications.smtp import PermanentSendError, SmtpSender, TransientSendError

__all__ = ["EmailConfigError", "EmailOutcome", "EmailReport", "EmailResult", "HodEmail", "InvalidAddressError",
           "MailSettings", "PermanentSendError", "SmtpSender", "TransientSendError", "build_hod_email",
           "run_email_jobs"]
