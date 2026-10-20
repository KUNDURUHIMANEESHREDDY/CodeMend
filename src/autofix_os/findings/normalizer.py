"""Normalize raw scanner output into finding records with stored evidence.

Scanner adapters emit plain dicts (see the contract in
``autofix_os/scanners/adapter.py``). This module is the only place those dicts
become :class:`~autofix_os.findings.models.Finding` objects, so that:

* every finding carries a normalized rule family and a stable fingerprint
  (:mod:`autofix_os.findings.fingerprint`);
* secret-bearing text is redacted **before** it is stored or printed -- a secret
  finding must never cause the secret value to appear in the database, a report
  or the terminal (spec section 5.1);
* every finding keeps a :class:`SourceObservation` pointing at the artifact that
  holds the raw tool output plus its SHA-256 checksum, so a report can be traced
  back to stored evidence (spec sections 5.2 and 5.3).

Adapter finding-dict contract
-----------------------------
``rule_id`` (required) plus ``category``, ``title``, ``description``,
``severity``, ``confidence``, ``exploitability``, ``file_path`` (repo-relative
POSIX), ``start_line``, ``end_line``, ``start_column``, ``end_column``,
``symbol``, ``remediation`` and ``evidence`` (scanner-native payload).
"""

from __future__ import annotations

import json
from typing import Any

from autofix_os.findings.fingerprint import compute_fingerprint, normalize_rule_family
from autofix_os.findings.models import EvidenceLocator, Finding, SourceObservation
from autofix_os.scanners.adapter import (
    FINDING_CATEGORIES,
    normalize_confidence,
    normalize_severity,
)
from autofix_os.security.redaction import redact_obj

MAX_TITLE = 400
MAX_DESCRIPTION = 2000
MAX_EXCERPT = 512
#: The locator is persisted in the database and shown in reports, so it holds
#: identifiers only: a short, redacted rule id (and the tool's own record id
#: when it has one). Never a raw tool payload.
MAX_LOCATOR_IDENTIFIER = 128


def _redacted_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = redact_obj(str(value))
    text = text.strip()
    return text[:limit] or None


def _artifact_ref(artifact: Any) -> tuple[str | None, str | None]:
    """Return ``(artifact_id, checksum)`` for an ORM Artifact or any duck type."""
    if artifact is None:
        return None, None
    return (
        getattr(artifact, "id", None),
        getattr(artifact, "checksum_sha256", None),
    )


def _locator(raw: dict[str, Any], file_path: str | None, start_line: int | None) -> EvidenceLocator:
    raw_evidence = raw.get("evidence")
    evidence: dict[str, Any] = raw_evidence if isinstance(raw_evidence, dict) else {}
    raw_locator = evidence.get("locator")
    locator: dict[str, Any] = raw_locator if isinstance(raw_locator, dict) else {}
    return EvidenceLocator(
        path=locator.get("path") or file_path,
        line=locator.get("line") or start_line,
        end_line=locator.get("end_line") or raw.get("end_line"),
        json_pointer=locator.get("json_pointer"),
        rule_id=_redacted_text(
            locator.get("rule_id") or raw.get("rule_id"), MAX_LOCATOR_IDENTIFIER
        ),
        record_id=_redacted_text(
            locator.get("record_id") or raw.get("record_id"), MAX_LOCATOR_IDENTIFIER
        ),
    )


def _excerpt(scanner_name: str, rule_id: str, title: str, file_path: str | None, line: int | None) -> str:
    location = f"{file_path}:{line}" if file_path else "project"
    return f"[{scanner_name}] {rule_id} at {location}: {title}"[:MAX_EXCERPT]


def normalize_finding(
    repository_id: str,
    analysis_run_id: str,
    commit_sha: str,
    scanner_name: str,
    scanner_version: str | None,
    raw: dict[str, Any],
    *,
    artifact: Any = None,
    tool_status: str = "completed",
    parser_version: str | None = None,
) -> Finding:
    """Normalize a single raw scanner finding."""
    rule_id = str(raw.get("rule_id") or "UNKNOWN")
    raw_title = raw.get("title") or raw.get("description") or rule_id
    title = _redacted_text(raw_title, MAX_TITLE) or rule_id
    description = _redacted_text(raw.get("description") or raw_title, MAX_DESCRIPTION)
    file_path = raw.get("file_path")
    if file_path:
        file_path = str(file_path).replace("\\", "/")
    start_line = raw.get("start_line")
    end_line = raw.get("end_line") or start_line
    symbol = _redacted_text(raw.get("symbol"), 512)

    category = str(raw.get("category") or "code_quality")
    if category not in FINDING_CATEGORIES:
        category = "code_quality"

    evidence = raw.get("evidence")
    redacted_evidence = redact_obj(evidence) if evidence is not None else None
    if isinstance(redacted_evidence, dict) and parser_version:
        redacted_evidence.setdefault("parser_version", parser_version)

    locator = _locator(raw, file_path, start_line)
    if isinstance(redacted_evidence, dict):
        # The stored locator must identify the observation on its own: two
        # findings can share a file and a line, so the rule goes in with it.
        # The scanner's own keys are kept -- they are what addresses the
        # artifact -- but nothing but identifiers is added.
        stored_locator = redacted_evidence.get("locator")
        if isinstance(stored_locator, dict):
            if locator.rule_id:
                stored_locator.setdefault("rule_id", locator.rule_id)
            if locator.record_id:
                stored_locator.setdefault("record_id", locator.record_id)

    family = normalize_rule_family(scanner_name, rule_id, title, symbol)
    fingerprint = compute_fingerprint(repository_id, family, file_path, start_line, title)
    artifact_id, checksum = _artifact_ref(artifact)

    observation = SourceObservation(
        scanner_name=scanner_name,
        scanner_version=scanner_version,
        rule_id=rule_id,
        tool_status=tool_status,
        artifact_id=artifact_id,
        artifact_checksum=checksum,
        locator=locator,
        excerpt=_excerpt(scanner_name, rule_id, title, file_path, start_line),
        payload=redacted_evidence if isinstance(redacted_evidence, dict) else None,
        is_primary=True,
    )

    return Finding(
        repository_id=repository_id,
        analysis_run_id=analysis_run_id,
        fingerprint=fingerprint,
        rule_family=family,
        category=category,
        rule_id=rule_id,
        title=title,
        description=description,
        severity=normalize_severity(raw.get("severity"), default="medium"),
        confidence=normalize_confidence(raw.get("confidence"), default="medium"),
        exploitability=raw.get("exploitability"),
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        start_column=raw.get("start_column"),
        end_column=raw.get("end_column"),
        symbol=symbol,
        remediation=_redacted_text(raw.get("remediation"), MAX_DESCRIPTION),
        source_scanner=scanner_name,
        source_evidence=redacted_evidence if isinstance(redacted_evidence, dict) else None,
        scanner_version=scanner_version,
        commit_sha=commit_sha,
        sources_count=1,
        sources=[observation],
    )


def normalize_findings(
    repository_id: str,
    analysis_run_id: str,
    commit_sha: str,
    scanner_name: str,
    scanner_version: str | None,
    raw_findings: list[dict[str, Any]],
    *,
    artifact: Any = None,
    tool_status: str = "completed",
    parser_version: str | None = None,
) -> list[Finding]:
    """Normalize every finding produced by one scanner execution.

    The keyword-only ``artifact`` is the stored raw-output artifact for that
    execution; its id and checksum become the evidence reference for each
    finding. The positional signature is unchanged for existing callers.
    """
    return [
        normalize_finding(
            repository_id,
            analysis_run_id,
            commit_sha,
            scanner_name,
            scanner_version,
            raw,
            artifact=artifact,
            tool_status=tool_status,
            parser_version=parser_version,
        )
        for raw in raw_findings
        if isinstance(raw, dict)
    ]


def group_findings(findings: list[Finding]) -> list[Finding]:
    """De-duplicate by fingerprint while keeping every source observation.

    The first observation wins as the representative (primary) finding; later
    observations with the same fingerprint are appended to its ``sources`` list
    and raise ``sources_count``. The representative keeps the *highest* severity
    and confidence seen, so grouping never silently downgrades a result
    (spec section 5.4).
    """
    grouped: dict[str, Finding] = {}
    order: list[str] = []
    severity_rank = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    confidence_rank = {"low": 0, "medium": 1, "high": 2}

    for finding in findings:
        existing = grouped.get(finding.fingerprint)
        if existing is None:
            finding.sources_count = max(1, len(finding.sources))
            if finding.sources:
                finding.sources[0].is_primary = True
            grouped[finding.fingerprint] = finding
            order.append(finding.fingerprint)
            continue

        for source in finding.sources:
            source.is_primary = False
            existing.sources.append(source)
        existing.sources_count = len(existing.sources)
        if severity_rank.get(finding.severity, 0) > severity_rank.get(existing.severity, 0):
            existing.severity = finding.severity
        if confidence_rank.get(finding.confidence, 0) > confidence_rank.get(existing.confidence, 0):
            existing.confidence = finding.confidence
        if not existing.rule_family and finding.rule_family:
            existing.rule_family = finding.rule_family

    return [grouped[fingerprint] for fingerprint in order]


def evidence_as_json(payload: dict[str, Any] | None) -> str | None:
    """Serialize a redacted evidence payload for storage."""
    if not payload:
        return None
    return json.dumps(payload, sort_keys=True, default=str)
