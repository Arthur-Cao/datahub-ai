"""Mail settings from the environment (`.env` is loaded by the CLI).

Only a LOCAL mail catcher is supported (Mailpit in Docker, ADR-041): SMTP_HOST must be this machine or the compose
service `mailpit`. There are no SMTP credentials and no TLS settings on purpose -- a real mail server would need both,
plus a decision about where messages may go, and is out of scope for this portfolio project.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from datahub_ai.notifications.message import InvalidAddressError, validate_address

LOCAL_SMTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "mailpit"})


class EmailConfigError(ValueError):
    """The mail settings are missing, malformed or point somewhere other than a local catcher."""


@dataclass(frozen=True)
class MailSettings:
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    mail_from: str = "datahub@example.test"
    app_base_url: str = "http://127.0.0.1:5173"

    def __post_init__(self) -> None:
        if self.smtp_host not in LOCAL_SMTP_HOSTS:
            raise EmailConfigError(f"SMTP_HOST must be a local mail catcher ({', '.join(sorted(LOCAL_SMTP_HOSTS))}), "
                                   f"got {self.smtp_host!r}; sending to a real mail server is not supported")
        if not 1 <= self.smtp_port <= 65535:
            raise EmailConfigError(f"SMTP_PORT must be 1-65535, got {self.smtp_port}")
        try:
            validate_address(self.mail_from)
        except InvalidAddressError as e:
            raise EmailConfigError(f"MAIL_FROM: {e}") from e
        url = urlsplit(self.app_base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
            raise EmailConfigError(f"APP_BASE_URL must be an http(s) URL without query, got {self.app_base_url!r}")

    @classmethod
    def from_env(cls) -> MailSettings:
        def get(name: str, default: str) -> str:
            return os.environ.get(name, "").strip() or default
        port = get("SMTP_PORT", "1025")
        if not port.isdigit():
            raise EmailConfigError(f"SMTP_PORT must be a number, got {port!r}")
        return cls(smtp_host=get("SMTP_HOST", cls.smtp_host), smtp_port=int(port),
                   mail_from=get("MAIL_FROM", cls.mail_from),
                   app_base_url=get("APP_BASE_URL", cls.app_base_url).rstrip("/"))
