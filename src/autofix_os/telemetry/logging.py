"""Structured logging, secret redaction, and terminal safety for AutoFix OS."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from autofix_os.config.redaction import redact_string

# Regex to strip ANSI escape codes and dangerous control characters
ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
DANGEROUS_CTRL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def sanitize_terminal_string(text: str) -> str:
    """Strip ANSI escape sequences and non-printable control chars to prevent terminal spoofing."""
    if not text:
        return text
    # Remove ANSI escape sequences
    cleaned = ANSI_ESCAPE_RE.sub("", text)
    # Remove control characters except standard whitespace (tab, newline, carriage return)
    cleaned = DANGEROUS_CTRL_RE.sub("", cleaned)
    return cleaned


class RedactingFormatter(logging.Formatter):
    """Custom formatter that redacts secrets and sanitizes terminal control characters."""

    def __init__(self, json_output: bool = False, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.json_output = json_output

    def format(self, record: logging.LogRecord) -> str:
        raw_msg = record.getMessage()
        sanitized_msg = sanitize_terminal_string(redact_string(raw_msg))

        if self.json_output:
            log_entry = {
                "timestamp": datetime.now(UTC).isoformat(),
                "level": record.levelname,
                "component": record.name,
                "message": sanitized_msg,
            }
            if hasattr(record, "run_id"):
                log_entry["run_id"] = record.run_id
            if hasattr(record, "attempt_id"):
                log_entry["attempt_id"] = record.attempt_id
            if hasattr(record, "scanner_id"):
                log_entry["scanner_id"] = record.scanner_id
            if hasattr(record, "duration_seconds"):
                log_entry["duration_seconds"] = record.duration_seconds
            return json.dumps(log_entry)

        # Standard stderr format: [LEVEL] [component] message
        return f"[{record.levelname}] [{record.name}] {sanitized_msg}"


_logger_initialized = False


def setup_logging(level: str = "INFO", json_format: bool = False) -> None:
    global _logger_initialized
    root_logger = logging.getLogger("autofix")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Avoid duplicate handlers
    root_logger.handlers.clear()

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(RedactingFormatter(json_output=json_format))
    root_logger.addHandler(handler)
    _logger_initialized = True


def get_logger(component: str = "core") -> logging.Logger:
    if not _logger_initialized:
        setup_logging()
    return logging.getLogger(f"autofix.{component}")
