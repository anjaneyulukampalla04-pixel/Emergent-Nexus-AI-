from app.config import settings
from app.observability import email


class FakeSMTP:
    sent = []
    started_tls = False

    def __init__(self, host, port, timeout):
        assert (host, port, timeout) == ("smtp.example.test", 587, 5)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def ehlo(self):
        return None

    def starttls(self, context):
        FakeSMTP.started_tls = context is not None

    def login(self, username, password):
        assert username == "smtp-user"
        assert password == "smtp-password"

    def send_message(self, message):
        self.sent.append(message)


def test_invitation_email_sends_over_starttls(monkeypatch):
    FakeSMTP.sent = []
    FakeSMTP.started_tls = False
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "smtp-user")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "smtp-password")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "Aether <no-reply@example.test>")
    monkeypatch.setattr(settings, "SMTP_USE_SSL", False)
    monkeypatch.setattr(settings, "SMTP_STARTTLS", True)
    monkeypatch.setattr(settings, "SMTP_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(email.smtplib, "SMTP", FakeSMTP)

    result = email.send_workspace_invitation(
        "person@example.test", "Research Team", "editor", "https://aether.test/accept-invite?token=one-time", "tomorrow"
    )

    assert result == "sent"
    assert FakeSMTP.started_tls is True
    assert len(FakeSMTP.sent) == 1
    assert "one-time" in FakeSMTP.sent[0].get_content()


def test_email_is_optional_but_production_plain_smtp_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    assert email.send_workspace_invitation("x@example.test", "Team", "reader", "url", "expiry") == "not_configured"

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "no-reply@example.test")
    monkeypatch.setattr(settings, "SMTP_USERNAME", None)
    monkeypatch.setattr(settings, "SMTP_PASSWORD", None)
    monkeypatch.setattr(settings, "SMTP_USE_SSL", False)
    monkeypatch.setattr(settings, "SMTP_STARTTLS", False)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert email.send_workspace_invitation("x@example.test", "Team", "reader", "url", "expiry") == "failed"
