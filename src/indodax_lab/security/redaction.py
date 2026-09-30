"""Secret redaction and sensitive string sanitization."""

from __future__ import annotations

import re
from collections.abc import Sequence

_QUOTED_VALUE = r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\[[^\]\r\n]*\]"""
_CREDENTIAL = re.compile(
    r"""(?i)(?P<prefix>(?<![\w-])["']?(?:api[_-]?key|secret[_-]?key|sign|password|token)"""
    r"""["']?\s*[:=]\s*)(?P<value>""" + _QUOTED_VALUE + r"""|[^\s,;}\]]+)"""
)
_AUTHORIZATION = re.compile(
    r"""(?i)(?P<prefix>(?<![\w-])["']?authorization["']?\s*[:=]\s*)"""
    r"""(?P<value>""" + _QUOTED_VALUE + r"""|[^\r\n}\]]+)"""
)
_AUTH_TOKEN = re.compile(r"(?i)(\b(?:bearer|basic)\s+)[\w./+=-]+")


def redact_text(
    text: str,
    custom_secrets: Sequence[str] | None = None,
    replacement: str = "[REDACTED]",
) -> str:
    """Sanitize sensitive strings, credentials, and API secrets from output text."""
    if not text:
        return text

    redacted = text
    # 1. Custom exact string matches (e.g. active API key or secret in memory)
    if custom_secrets:
        for secret in custom_secrets:
            if secret:
                redacted = redacted.replace(secret, replacement)

    def mask(match: re.Match[str]) -> str:
        value = match["value"]
        quote = value[0] if value[0] in "\"'" else ""
        return match["prefix"] + quote + replacement + quote

    for pattern in (_AUTHORIZATION, _CREDENTIAL):
        redacted = pattern.sub(mask, redacted)
    redacted = _AUTH_TOKEN.sub(lambda match: match[1] + replacement, redacted)

    return redacted
