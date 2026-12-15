"""Regex secrets scanner -- local, dependency-free secret detection.

This adapter is **experimental**: it is registered and runnable when explicitly
enabled, but it is not part of the validated Phase 2 matrix (see
:mod:`autofix_os.scanners.matrix`), so ``spec.supported`` is ``False``.

It is deliberately narrow: four high-signal patterns, no entropy analysis. A hit
means "a pattern resembling a secret is present", never "this credential is
live". Matched text is redacted before it is stored, exactly like the real
detect-secrets adapter, so a scan can never persist a plaintext credential.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from autofix_os.config.redaction import redact_string
from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    to_repo_relative,
)
from autofix_os.scanners.matrix import DEFAULT_EXCLUDED_DIRS, applicability_reason

SPEC = ScannerSpec(
    scanner_id="secrets-regex",
    display_name="Regex secrets scanner",
    category="secret",
    capabilities=("secret_detection", "regex_scan"),
    languages=frozenset(),  # language-agnostic: scans every text file
    executable="",
    version_args=(),
    requires_network=False,
    severity_map=(
        ("SECRET_AWS_KEY", "critical"),
        ("SECRET_PRIVATE_KEY", "critical"),
        ("SECRET_GITHUB_TOKEN", "critical"),
        ("SECRET_GENERIC_TOKEN", "high"),
    ),
    supported=False,
    doc_url="https://github.com/Yelp/detect-secrets",
    notes="In-process regex scanner, not a validated matrix scanner. "
    "Four high-signal patterns only; matched text is redacted before storage.",
)

#: ``(rule_id, compiled pattern, severity, confidence)``
PATTERNS: list[tuple[str, re.Pattern[str], str, str]] = [
    ("SECRET_AWS_KEY", re.compile(r"AKIA[0-9A-Z]{16}"), "critical", "high"),
    ("SECRET_PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "critical", "high"),
    ("SECRET_GITHUB_TOKEN", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "critical", "high"),
    (
        "SECRET_GENERIC_TOKEN",
        re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
        "high",
        "medium",
    ),
]

#: Directories a secret scan must never walk into (caches, VCS state, vendored deps).
_IGNORED_DIRS: frozenset[str] = frozenset(DEFAULT_EXCLUDED_DIRS)

#: Files larger than this are not text we should be regex-scanning.
_MAX_FILE_BYTES = 1_000_000


class SecretsAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, broker: Any = None) -> None:
        # Accepted for signature parity with the subprocess adapters; the regex
        # scanner never spawns a process and never inspects a broker.
        self.broker = broker
        self.version: str = "1.0.0"

    def is_available(self) -> bool:
        """Always available: this is pure in-process Python."""
        return True

    def scan_command(self) -> list[str]:
        return []

    def iter_files(self, root: Path) -> list[Path]:
        """Every scannable regular file under *root*, deterministic order."""
        files: list[Path] = []
        for path in sorted(root.rglob("*")):
            if any(part in _IGNORED_DIRS for part in path.parts):
                continue
            if not path.is_file():
                continue
            files.append(path)
        return files

    def scan_file(self, path: Path, root: Path) -> list[dict[str, Any]]:
        """Findings for one file (at most one per matching pattern per line)."""
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                return []
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
        relative = to_repo_relative(str(path), root)
        findings: list[dict[str, Any]] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule_id, pattern, severity, confidence in PATTERNS:
                if pattern.search(line):
                    findings.append(
                        {
                            "category": "secret",
                            "rule_id": rule_id,
                            "title": f"Potential secret detected ({rule_id})"[:400],
                            "description": (
                                "A pattern resembling a secret was found. The matched text is not "
                                "stored; verify and rotate the credential if it is real."
                            ),
                            "severity": severity,
                            "confidence": confidence,
                            "file_path": relative,
                            "start_line": lineno,
                            "end_line": lineno,
                            "start_column": None,
                            "end_column": None,
                            "symbol": rule_id,
                            "remediation": "Rotate the credential and remove it from history if it is real.",
                            "evidence": {
                                "locator": {"path": relative, "line": lineno},
                                "rule_id": rule_id,
                                "redacted_line": redact_string(line[:200]),
                            },
                        }
                    )
                    break
        return findings

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        command = self.scan_command()
        reason = applicability_reason(SPEC, repo_path, languages)
        if reason is not None:
            return failure_result(
                self.name, status=ScannerStatus.UNSUPPORTED, error=reason, reason=reason, command=command
            )
        if not self.is_available():
            msg = f"{self.name} executable not found"
            return failure_result(
                self.name, status=ScannerStatus.NOT_INSTALLED, error=msg, reason=msg, command=command
            )

        root = Path(repo_path)
        findings: list[dict[str, Any]] = []
        for path in self.iter_files(root):
            findings.extend(self.scan_file(path, root))
        findings.sort(
            key=lambda f: (
                str(f.get("file_path") or ""),
                f.get("start_line") or 0,
                str(f.get("rule_id") or ""),
            )
        )
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            status=ScannerStatus.COMPLETED.value,
            findings=findings,
            exit_code=0,
            command=command,
            parser_version=PARSER_CONTRACT_VERSION,
            capabilities=SPEC.capabilities,
        )


SecretsScanner = SecretsAdapter