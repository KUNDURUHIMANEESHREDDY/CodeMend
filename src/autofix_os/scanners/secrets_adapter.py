"""Simple secrets scanner (regex-based, no external dependency)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import ScannerResult

PATTERNS = [
    ("SECRET_AWS_KEY", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("SECRET_PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("SECRET_GENERIC_TOKEN", re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
    ("SECRET_GITHUB_TOKEN", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
]


class SecretsAdapter:
    name = "secrets-regex"
    version = "1.0.0"

    def is_available(self) -> bool:
        return True

    def run(self, repo_path: str, timeout: int = 300) -> ScannerResult:
        root = Path(repo_path)
        findings: list[dict[str, Any]] = []
        ignored = {".git", "node_modules", "vendor", ".venv", "venv", "__pycache__"}
        for p in root.rglob("*"):
            if any(part in ignored for part in p.parts):
                continue
            if not p.is_file():
                continue
            try:
                if p.stat().st_size > 1_000_000:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                for rid, pat in PATTERNS:
                    if pat.search(line):
                        findings.append({
                            "category": "secret",
                            "rule_id": rid,
                            "title": f"Potential secret detected ({rid})",
                            "description": "A pattern resembling a secret was found. Verify and rotate if real.",
                            "severity": "high",
                            "confidence": "medium",
                            "file_path": str(p.relative_to(root)),
                            "start_line": lineno,
                            "end_line": lineno,
                            "evidence": {"line": line[:200]},
                        })
                        break
        return ScannerResult(scanner_name=self.name, scanner_version=self.version, status="completed", findings=findings)


SecretsScanner = SecretsAdapter