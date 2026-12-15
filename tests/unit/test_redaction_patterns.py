"""H3/D7 regression: every credential shape the audit reproduced is redacted.

Before this fix ``security.redaction`` and ``config.redaction`` each carried their
own short list and all six shapes below survived both of them
(reports/audit-security.md H3). Each value must be absent from the redacted text
while an unrelated benign string must be left untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from autofix_os.config.redaction import redact_string
from autofix_os.security.redaction import redact_obj, redact_text

Redactor = Callable[[str], str]

# (label, text containing the credential, the value that must not survive)
CREDENTIAL_SHAPES: list[tuple[str, str, str]] = [
    (
        "aws_secret_access_key",
        "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    ),
    (
        "google_api_key",
        "AIzaSyA1234567890abcdefghijklmnopqrstuv",
        "AIzaSyA1234567890abcdefghijklmnopqrstuv",
    ),
    (
        "npm_token",
        "//registry.npmjs.org/:_authToken=npm_abcdefghijklmnopqrstuvwxyz0123456789",
        "npm_abcdefghijklmnopqrstuvwxyz0123456789",
    ),
    (
        "azure_sas_signature",
        "https://acct.blob.core.windows.net/c?sv=2021&ss=b&sig=AbCdEf1234567890%2Fxyz",
        "AbCdEf1234567890%2Fxyz",
    ),
    (
        "jwt",
        "Authorization: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        ".eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    ),
    (
        "postgres_uri_userinfo",
        "postgres://admin:S3cr3tP4ss@db.internal:5432/prod",
        "S3cr3tP4ss",
    ),
    ("mysql_uri_userinfo", "mysql://root:hunter2@127.0.0.1/app", "hunter2"),
    ("redis_uri_userinfo", "redis://default:s3cretpass@cache:6379/0", "s3cretpass"),
    (
        "json_quoted_password",
        '{"password": "hunter2"}',
        "hunter2",
    ),
    (
        "json_quoted_api_key",
        '{"api_key": "example-value"}',
        "example-value",
    ),
    (
        "quoted_multiword_password",
        'password = "correct horse battery staple"',
        "correct horse battery staple",
    ),
]


@pytest.mark.parametrize("redact", [redact_text, redact_string], ids=["security", "config"])
@pytest.mark.parametrize(
    ("label", "text", "secret"),
    CREDENTIAL_SHAPES,
    ids=[shape[0] for shape in CREDENTIAL_SHAPES],
)
def test_credential_shape_is_redacted(redact: Redactor, label: str, text: str, secret: str) -> None:
    out = redact(text)
    assert secret not in out, f"{label} survived {redact.__module__}: {out!r}"
    assert "[REDACTED]" in out


@pytest.mark.parametrize("redact", [redact_text, redact_string], ids=["security", "config"])
def test_benign_token_budget_is_not_mangled(redact: Redactor) -> None:
    benign = "token_budget = 5; prompt_tokens = 1200; total_tokens = 3400"
    assert redact(benign) == benign


def test_redact_obj_redacts_nested_evidence() -> None:
    payload = {
        "evidence": {"line": "postgres://admin:S3cr3tP4ss@db.internal:5432/prod"},
        "items": ["AIzaSyA1234567890abcdefghijklmnopqrstuv"],
        "token_budget": 5,
    }
    redacted = redact_obj(payload)
    assert "S3cr3tP4ss" not in str(redacted)
    assert "AIzaSyA1234567890abcdefghijklmnopqrstuv" not in str(redacted)
    assert redacted["token_budget"] == 5


def test_subprocess_output_is_redacted_and_flattened() -> None:
    """A failing git/gh message can echo a credential-bearing remote URL."""
    from autofix_os.security.redaction import safe_subprocess_message

    raw = (
        "fatal: unable to access 'https://x-access-token:ghp_123456789012345678901234@github.com/o/r/'"
        "\n\x1b[31mreturned\x1b[0m error"
    )
    out = safe_subprocess_message(raw)
    assert "ghp_123456789012345678901234" not in out
    assert "\x1b" not in out
    assert "\n" not in out
