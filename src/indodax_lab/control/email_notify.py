"""Email copy of trader notifications (CR-20261022 §5). Stdlib SMTP; off unless configured.

Env: INDODAX_SMTP_HOST, INDODAX_SMTP_PORT (465 = implicit TLS, else STARTTLS), INDODAX_SMTP_USER,
INDODAX_SMTP_PASSWORD, INDODAX_SMTP_FROM, INDODAX_SMTP_TO (comma-separated). Email can only
inform: approvals stay on Telegram and the console. A failed send is logged without the password
and never changes a trading decision.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from collections.abc import Callable, Mapping
from email.message import EmailMessage
from typing import Any

logger = logging.getLogger("email_notify")


class EmailNotifier:
    def __init__(
        self, *, host: str, port: int, user: str, password: str, sender: str,
        recipients: tuple[str, ...], smtp_factory: Callable[..., Any] | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.host, self.port, self.user, self._password = host, port, user, password
        self.sender, self.recipients, self.timeout = sender, recipients, timeout
        self._factory = smtp_factory or (smtplib.SMTP_SSL if port == 465 else smtplib.SMTP)

    @classmethod
    def from_env(cls, env: Mapping[str, str], **kwargs: Any) -> EmailNotifier | None:
        values = {k: (env.get(f"INDODAX_SMTP_{k}") or "").strip()
                  for k in ("HOST", "PORT", "USER", "PASSWORD", "FROM", "TO")}
        if not values["HOST"] or not values["TO"]:
            return None
        recipients = tuple(r.strip() for r in values["TO"].split(",") if r.strip())
        return cls(host=values["HOST"], port=int(values["PORT"] or 587), user=values["USER"],
                   password=values["PASSWORD"], sender=values["FROM"] or values["USER"],
                   recipients=recipients, **kwargs)

    def send(self, subject: str, body: str) -> bool:
        message = EmailMessage()
        message["Subject"], message["From"] = subject, self.sender
        message["To"] = ", ".join(self.recipients)
        message.set_content(body)
        context = ssl.create_default_context()
        try:
            if self.port == 465:
                client = self._factory(self.host, self.port, timeout=self.timeout, context=context)
            else:
                client = self._factory(self.host, self.port, timeout=self.timeout)
            with client as smtp:
                if self.port != 465:
                    smtp.starttls(context=context)
                if self.user:
                    smtp.login(self.user, self._password)
                smtp.send_message(message)
        except Exception as exc:  # noqa: BLE001 - delivery is best effort, never a decision
            logger.warning("email to %s failed: %s", self.host, type(exc).__name__)
            return False
        return True

    def __repr__(self) -> str:
        return f"EmailNotifier(host={self.host!r}, to={self.recipients!r}, password=<redacted>)"
