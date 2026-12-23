"""The e-mail that asks a head of department to approve a change request (ADR-041).

Deliberately minimal: request number, object name, requester and a link to the portal. The proposed definition and
the justification are NOT included -- an e-mail cannot be recalled and is not covered by the RESTRICTED rule, while
the portal shows the request only after sign-in and masks what the reader's role may not see.

Header safety: addresses are validated, and `email.message.EmailMessage` (policy `default`) refuses header values
with line breaks, so a crafted value cannot add headers or recipients.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import EmailMessage

_ADDRESS = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_OBJECT_LABEL = {"TABLE": "table", "COLUMN": "column"}


class InvalidAddressError(ValueError):
    """Not a plain e-mail address (display names, line breaks and lists are refused)."""


def validate_address(address: str) -> str:
    if len(address) > 254 or not _ADDRESS.fullmatch(address):
        raise InvalidAddressError(f"not a valid e-mail address: {address!r}")
    return address


def _plain(text: str) -> str:
    """One line of plain text: control characters (including line breaks) become spaces."""
    return _CONTROL.sub(" ", text).strip()


@dataclass(frozen=True)
class HodEmail:
    request_id: int
    object_type: str
    full_name: str
    requester: str
    recipient_name: str
    recipient_address: str


def build_hod_email(e: HodEmail, *, mail_from: str, app_base_url: str) -> EmailMessage:
    validate_address(e.recipient_address)
    validate_address(mail_from)
    link = f"{app_base_url.rstrip('/')}/requests/{int(e.request_id)}"
    msg = EmailMessage()
    msg["From"] = mail_from
    msg["To"] = e.recipient_address
    msg["Subject"] = f"DataHub AI: change request #{int(e.request_id)} waits for your approval"
    msg.set_content(
        f"Hello {_plain(e.recipient_name)},\n\n"
        f"{_plain(e.requester)} submitted change request #{int(e.request_id)} for the "
        f"{_OBJECT_LABEL.get(e.object_type, 'object')} {_plain(e.full_name)}.\n"
        f"As their head of department, please review it in DataHub AI:\n\n"
        f"{link}\n\n"
        f"The proposed change is shown in the portal after you sign in; it is not included in this e-mail.\n"
        f"After your approval, the Data Governance team gives the final approval.\n\n"
        f"-- DataHub AI (automatic message, synthetic demo data)\n")
    return msg
