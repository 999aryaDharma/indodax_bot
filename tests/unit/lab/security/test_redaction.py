"""Tests for secret redaction and credential masking."""

from __future__ import annotations

import json
import logging

import pytest

from indodax_lab.observability.logging import RedactingJsonFormatter
from indodax_lab.security.redaction import redact_text


def test_redact_api_key_and_secret() -> None:
    raw = "Request with api_key='abcdef1234567890' and secret_key='secret_key_9876543210'"
    clean = redact_text(raw)
    assert "abcdef1234567890" not in clean
    assert "secret_key_9876543210" not in clean
    assert "[REDACTED]" in clean


def test_redact_custom_secret() -> None:
    active_token = "my_custom_super_secret_token_12345"
    raw = f"Connecting to exchange using token={active_token}"
    clean = redact_text(raw, custom_secrets=[active_token])
    assert active_token not in clean
    assert "[REDACTED]" in clean


def test_redact_empty_or_clean_text() -> None:
    assert redact_text("") == ""
    clean = "Normal trading message with order_id=ord_123 qty=0.5"
    assert redact_text(clean) == clean


@pytest.mark.parametrize(
    "raw, secrets",
    [
        (
            '{"password":"hidden-password","api_key":"abcdefghij","note":"keep"}',
            ["hidden-password", "abcdefghij"],
        ),
        ("{'secret_key': 'with spaces', 'token': 'tiny'}", ["with spaces", "tiny"]),
        (
            '{"password":"escaped\\"secret","authorization":"Basic dXNlcjpzZWNyZXQ="}',
            ["escaped", "dXNlcjpzZWNyZXQ="],
        ),
        ("Authorization: Bearer hidden-token\nordinary message", ["hidden-token"]),
        ("Authorization=Basic short-value", ["short-value"]),
        ('{"authorization":"Custom signed credential", "note":"safe"}', ["signed credential"]),
        ("token=x api_key=ab password=cd", ["token=x", "api_key=ab", "password=cd"]),
    ],
)
def test_quoted_credentials_and_authorization_are_redacted(raw, secrets):
    clean = redact_text(raw)
    assert all(secret not in clean for secret in secrets)
    assert "[REDACTED]" in clean
    if raw.startswith('{"'):
        assert json.loads(clean)
    assert redact_text(clean) == clean


def test_shared_logging_caller_redacts_message_and_exception():
    raw = '{"password":"message-secret","api_key":"abcdefghij"}'
    try:
        raise ValueError('{"authorization":"Basic exception-secret"}')
    except ValueError:
        import sys

        record = logging.LogRecord("test", logging.ERROR, __file__, 1, raw, (), sys.exc_info())
    body = json.loads(RedactingJsonFormatter().format(record))
    assert "message-secret" not in body["message"]
    assert "abcdefghij" not in body["message"]
    assert "exception-secret" not in body["exception"]
