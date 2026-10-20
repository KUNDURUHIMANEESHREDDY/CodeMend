"""Secret and sensitive data redaction for configs, logs, and terminal output."""

from __future__ import annotations

from typing import Any

# The single shared list lives in the security utility module (audit H3/D7).
from autofix_os.security.redaction import SECRET_PATTERNS

SENSITIVE_KEY_NAMES = {
    "api_key",
    "access_token",
    "auth_token",
    "secret",
    "password",
    "client_secret",
    "private_key",
    "credential",
    "authorization",
}

NON_SENSITIVE_KEY_NAMES = {
    "token_budget",
    "token_budget_per_run",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
}


def redact_string(text: str) -> str:
    if not text:
        return text
    result = text
    for pattern in SECRET_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return result


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    redacted: dict[str, Any] = {}
    for key, value in data.items():
        key_lower = str(key).lower()
        is_sensitive = False
        if key_lower not in NON_SENSITIVE_KEY_NAMES and (
            key_lower == "token"
            or key_lower.endswith("_token")
            or any(sens in key_lower for sens in SENSITIVE_KEY_NAMES)
        ):
            is_sensitive = True

        if is_sensitive:
            redacted[key] = "[REDACTED]" if value is not None else None
        elif isinstance(value, dict):
            redacted[key] = redact_dict(value)
        elif isinstance(value, list):
            redacted[key] = [
                redact_dict(item) if isinstance(item, dict)
                else redact_string(item) if isinstance(item, str)
                else item
                for item in value
            ]
        elif isinstance(value, str):
            redacted[key] = redact_string(value)
        else:
            redacted[key] = value
    return redacted


def strip_none_values(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively strip None values from dictionary for TOML compatibility."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if value is None:
            continue
        if isinstance(value, dict):
            cleaned[key] = strip_none_values(value)
        elif isinstance(value, list):
            cleaned[key] = [
                strip_none_values(item) if isinstance(item, dict) else item
                for item in value
                if item is not None
            ]
        else:
            cleaned[key] = value
    return cleaned
