"""Normalize scanner results into Finding records."""

from __future__ import annotations

from typing import Any

from autofix_os.findings.fingerprint import compute_fingerprint
from autofix_os.findings.models import Finding


def normalize_findings(
    repository_id: str,
    analysis_run_id: str,
    commit_sha: str,
    scanner_name: str,
    scanner_version: str | None,
    raw_findings: list[dict[str, Any]],
) -> list[Finding]:

    out: list[Finding] = []
    for rf in raw_findings:
        fp = compute_fingerprint(repository_id, rf["rule_id"], rf.get("file_path"), rf.get("start_line"), rf.get("title"))
        out.append(Finding(
            repository_id=repository_id,
            analysis_run_id=analysis_run_id,
            fingerprint=fp,
            category=rf.get("category", "code_quality"),
            rule_id=rf["rule_id"],
            title=rf.get("title", rf["rule_id"]),
            description=rf.get("description"),
            severity=rf.get("severity", "medium"),
            confidence=rf.get("confidence", "medium"),
            file_path=rf.get("file_path"),
            start_line=rf.get("start_line"),
            end_line=rf.get("end_line"),
            source_scanner=scanner_name,
            source_evidence=rf.get("evidence"),
            scanner_version=scanner_version,
            commit_sha=commit_sha,
        ))
    return out