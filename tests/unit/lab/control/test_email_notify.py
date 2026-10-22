from __future__ import annotations

from indodax_lab.control.email_notify import EmailNotifier


class FakeSMTP:
    sent: list = []
    calls: list = []
    fail = False

    def __init__(self, host, port, timeout, context=None):  # noqa: ANN001
        FakeSMTP.calls.append(("connect", host, port, context is not None))

    def __enter__(self):
        return self

    def __exit__(self, *exc):  # noqa: ANN002
        return False

    def starttls(self, context):  # noqa: ANN001
        FakeSMTP.calls.append(("starttls",))

    def login(self, user, password):  # noqa: ANN001
        if FakeSMTP.fail:
            raise OSError("auth failed for " + password)
        FakeSMTP.calls.append(("login", user))

    def send_message(self, message):  # noqa: ANN001
        FakeSMTP.sent.append(message)


ENV = {"INDODAX_SMTP_HOST": "smtp.example.com", "INDODAX_SMTP_PORT": "587",
       "INDODAX_SMTP_USER": "bot@example.com", "INDODAX_SMTP_PASSWORD": "hunter2",
       "INDODAX_SMTP_TO": "owner@example.com, backup@example.com"}


def test_unconfigured_email_is_off() -> None:
    assert EmailNotifier.from_env({}) is None
    assert EmailNotifier.from_env({"INDODAX_SMTP_HOST": "h"}) is None


def test_starttls_login_and_send() -> None:
    FakeSMTP.sent, FakeSMTP.calls, FakeSMTP.fail = [], [], False
    notifier = EmailNotifier.from_env(ENV, smtp_factory=FakeSMTP)
    assert notifier.send("Exit btc_idr", "jual 0.0001 @ 1.000.000.000") is True
    assert [c[0] for c in FakeSMTP.calls] == ["connect", "starttls", "login"]
    [message] = FakeSMTP.sent
    assert message["To"] == "owner@example.com, backup@example.com"
    assert message["From"] == "bot@example.com"
    assert "hunter2" not in repr(notifier)


def test_port_465_uses_implicit_tls() -> None:
    FakeSMTP.sent, FakeSMTP.calls, FakeSMTP.fail = [], [], False
    notifier = EmailNotifier.from_env({**ENV, "INDODAX_SMTP_PORT": "465"}, smtp_factory=FakeSMTP)
    assert notifier.send("s", "b")
    assert FakeSMTP.calls[0] == ("connect", "smtp.example.com", 465, True)
    assert ("starttls",) not in FakeSMTP.calls


def test_a_failed_send_returns_false_and_never_logs_the_password(caplog) -> None:
    FakeSMTP.sent, FakeSMTP.calls, FakeSMTP.fail = [], [], True
    notifier = EmailNotifier.from_env(ENV, smtp_factory=FakeSMTP)
    assert notifier.send("s", "b") is False
    assert "hunter2" not in caplog.text
