"""Deliver a message to the local mail catcher with the standard library's `smtplib` (no extra dependency).

Errors are split the way SMTP itself splits them: connection problems and 4xx replies are worth retrying
(TransientSendError); 5xx replies such as a refused recipient are not (PermanentSendError).
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Protocol

from datahub_ai.notifications.config import MailSettings


class TransientSendError(Exception):
    """Try again later: the server was unreachable, timed out or answered 4xx."""


class PermanentSendError(Exception):
    """Do not retry: the server refused the message (5xx)."""


class Sender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SmtpSender:
    def __init__(self, settings: MailSettings, *, timeout: float = 10.0) -> None:
        self._settings = settings
        self._timeout = timeout

    def send(self, message: EmailMessage) -> None:
        try:
            with smtplib.SMTP(self._settings.smtp_host, self._settings.smtp_port, timeout=self._timeout) as smtp:
                smtp.send_message(message)
        except smtplib.SMTPRecipientsRefused as e:
            codes = [code for code, _ in e.recipients.values()]
            raise (TransientSendError if all(400 <= c < 500 for c in codes) else PermanentSendError)(
                f"recipient refused: {codes}") from e
        except smtplib.SMTPResponseException as e:
            raise (TransientSendError if 400 <= e.smtp_code < 500 else PermanentSendError)(
                f"SMTP {e.smtp_code}: {e.smtp_error!r}") from e
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError) as e:
            raise TransientSendError(f"{type(e).__name__}: {e}") from e
        except smtplib.SMTPException as e:
            raise PermanentSendError(f"{type(e).__name__}: {e}") from e
