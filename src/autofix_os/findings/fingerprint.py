"""Fingerprinting for finding deduplication."""

from __future__ import annotations

import hashlib


def compute_fingerprint(
    repository_id: str,
    rule_id: str,
    file_path: str | None,
    start_line: int | None,
    title: str | None = None,
) -> str:
    """Stable fingerprint for a finding. Severity/confidence excluded so re-scans match."""
    parts = [repository_id, rule_id, file_path or "", str(start_line or 0), (title or "").strip().lower()]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()