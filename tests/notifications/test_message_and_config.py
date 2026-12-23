"""E-mail template, mail settings and SMTP error mapping (Phase 10b, ADR-041). No network, no database."""

from __future__ import annotations

import smtplib

import pytest

from datahub_ai.notifications import (EmailConfigError, HodEmail, InvalidAddressError, MailSettings,
                                      PermanentSendError, SmtpSender, TransientSendError, build_hod_email)

EMAIL = HodEmail(request_id=12, object_type="COLUMN", full_name="ecommerce_dev.sales.order_details.quantity",
                 requester="robert.robinson", recipient_name="Erin Herrera",
                 recipient_address="erin.herrera@datahub-demo.example.com")


def _build(e: HodEmail = EMAIL):
    return build_hod_email(e, mail_from="datahub@example.test", app_base_url="http://127.0.0.1:5173/")


def test_the_message_names_the_request_and_links_to_it_without_the_proposed_text():
    msg = _build()
    assert msg["To"] == "erin.herrera@datahub-demo.example.com"
    assert msg["From"] == "datahub@example.test"
    assert msg["Subject"] == "DataHub AI: change request #12 waits for your approval"
    body = msg.get_content()
    assert "Hello Erin Herrera," in body
    assert "robert.robinson submitted change request #12 for the column ecommerce_dev.sales.order_details.quantity." in body
    assert "http://127.0.0.1:5173/requests/12\n" in body                      # no double slash
    assert "it is not included in this e-mail" in body
    # HodEmail has no field for the definition or the justification: the template cannot leak them.
    assert set(HodEmail.__dataclass_fields__) == {"request_id", "object_type", "full_name", "requester",
                                                   "recipient_name", "recipient_address"}


@pytest.mark.parametrize("address", [
    "erin@example.com\r\nBcc: attacker@example.org",      # header injection
    "Erin <erin@example.com>",                             # display names are not accepted
    "erin@example.com, other@example.org",                 # lists are not accepted
    "erin@localhost", "", "no-at-sign.example.com",
])
def test_refuses_anything_but_one_plain_address(address):
    with pytest.raises(InvalidAddressError):
        _build(HodEmail(**{**EMAIL.__dict__, "recipient_address": address}))


def test_line_breaks_in_names_stay_inside_the_body():
    msg = _build(HodEmail(**{**EMAIL.__dict__, "recipient_name": "Erin\r\nBcc: x@example.org"}))
    assert msg["Bcc"] is None
    assert "Hello Erin  Bcc: x@example.org," in msg.get_content()


def test_settings_default_to_the_local_mail_catcher(monkeypatch):
    for name in ("SMTP_HOST", "SMTP_PORT", "MAIL_FROM", "APP_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    assert MailSettings.from_env() == MailSettings("127.0.0.1", 1025, "datahub@example.test", "http://127.0.0.1:5173")
    monkeypatch.setenv("SMTP_HOST", "mailpit")
    monkeypatch.setenv("APP_BASE_URL", "http://127.0.0.1:8080/")
    s = MailSettings.from_env()
    assert (s.smtp_host, s.app_base_url) == ("mailpit", "http://127.0.0.1:8080")


@pytest.mark.parametrize("env,match", [
    ({"SMTP_HOST": "smtp.gmail.com"}, "local mail catcher"),
    ({"SMTP_HOST": "10.0.0.5"}, "local mail catcher"),
    ({"SMTP_PORT": "abc"}, "SMTP_PORT"),
    ({"SMTP_PORT": "70000"}, "SMTP_PORT"),
    ({"MAIL_FROM": "DataHub <datahub@example.test>"}, "MAIL_FROM"),
    ({"APP_BASE_URL": "javascript:alert(1)"}, "APP_BASE_URL"),
    ({"APP_BASE_URL": "http://127.0.0.1:5173/?next=evil"}, "APP_BASE_URL"),
])
def test_refuses_remote_or_malformed_settings(monkeypatch, env, match):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(EmailConfigError, match=match):
        MailSettings.from_env()


class _FakeSmtp:
    error: Exception | None = None
    sent: list = []

    def __init__(self, host, port, timeout):
        self.args = (host, port, timeout)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def send_message(self, message):
        if _FakeSmtp.error:
            raise _FakeSmtp.error
        _FakeSmtp.sent.append(message)


@pytest.mark.parametrize("error,expected", [
    (ConnectionRefusedError("refused"), TransientSendError),
    (smtplib.SMTPServerDisconnected("gone"), TransientSendError),
    (smtplib.SMTPResponseException(451, b"try later"), TransientSendError),
    (smtplib.SMTPResponseException(554, b"rejected"), PermanentSendError),
    (smtplib.SMTPRecipientsRefused({"a@example.com": (550, b"no such user")}), PermanentSendError),
    (smtplib.SMTPRecipientsRefused({"a@example.com": (452, b"mailbox full")}), TransientSendError),
])
def test_smtp_errors_are_split_into_retry_and_give_up(monkeypatch, error, expected):
    monkeypatch.setattr(smtplib, "SMTP", _FakeSmtp)
    _FakeSmtp.error = error
    with pytest.raises(expected):
        SmtpSender(MailSettings()).send(_build())


def test_smtp_sender_delivers_to_the_configured_catcher(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", _FakeSmtp)
    _FakeSmtp.error, _FakeSmtp.sent = None, []
    SmtpSender(MailSettings(smtp_port=2525)).send(_build())
    assert len(_FakeSmtp.sent) == 1
