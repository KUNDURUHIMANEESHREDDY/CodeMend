"""Secret redaction helpers.

:data:`SECRET_PATTERNS` is the ONE pattern list, imported by
:mod:`autofix_os.config.redaction`, so the artifact/terminal path and the
config/log path cannot drift apart again. Findings H3/D7 of the security audit:
AWS secret access keys, Google API keys, npm tokens, Azure SAS signatures, JWTs
and URI-embedded passwords used to survive both redactors.
"""

from __future__ import annotations

import re
from typing import Any

#: Ordered so structured credential shapes are consumed before the generic
#: ``key = value`` rule. Every pattern matches the whole secret; the replacement
#: is always ``[REDACTED]``, so callers need no capture groups.
SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"github_pat_[A-Za-z0-9_]{22,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[0-9]{10,}-[A-Za-z0-9-]+"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)aws_secret_access_key\s*[:=]\s*[A-Za-z0-9/+=]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"npm_[A-Za-z0-9]{36}"),
    re.compile(r"(?i)\bsig=[A-Za-z0-9%]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"),
    re.compile(
        r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|rediss|redis|mongodb(?:\+srv)?"
        r"|amqp|mssql)://[^/\s:@]*:[^/\s@]+@"
    ),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(
        r"(?i)(api[_-]?key|access[_-]?key|token|password|passwd|secret|client[_-]?secret)"
        r"[\"']?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
    ),
)

#: ANSI escape sequences and control characters that could spoof a terminal.
ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
DANGEROUS_CTRL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def sanitize_terminal_text(text: str) -> str:
    """Strip ANSI escapes and control characters, keeping tab/newline/CR."""
    if not text:
        return text
    return DANGEROUS_CTRL_RE.sub("", ANSI_ESCAPE_RE.sub("", text))


def safe_subprocess_message(text: str, limit: int = 2000) -> str:
    """One-line, redacted, ANSI-free rendering of subprocess output.

    Git and ``gh`` write the remote URL into their errors, and a CI remote can
    embed a credential, so output is never interpolated into an exception
    message verbatim.
    """
    cleaned = sanitize_terminal_text(redact_text(text or "")).strip()
    return re.sub(r"\s+", " ", cleaned)[:limit]


#: Backwards-compatible alias for the pre-fix name.
PATTERNS: tuple[re.Pattern[str], ...] = SECRET_PATTERNS


def redact_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(x) for x in obj]
    return obj
