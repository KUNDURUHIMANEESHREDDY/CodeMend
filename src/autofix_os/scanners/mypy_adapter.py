"""mypy adapter -- real Python type checking (Phase 2 matrix).

Verified against ``mypy 2.4.0``:

* ``mypy --output json --no-incremental --no-color-output .``
* the JSON output is **JSON Lines** (one object per line), while older mypy
  versions emit the classic ``file:line: severity: message [code]`` text form --
  both are parsed so the adapter degrades honestly instead of failing.
* exit ``0`` = no errors, ``1`` = type errors found, ``2`` = blocking/usage error
* JSON fields: ``file``, ``line``, ``column``, ``end_line``, ``end_column``,
  ``message``, ``hint``, ``code``, ``severity``.

``--no-incremental`` keeps mypy from writing ``.mypy_cache`` into the scanned
repository: a scan must never mutate the target.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
    normalize_severity,
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import applicability_reason

SPEC = ScannerSpec(
    scanner_id="mypy",
    display_name="mypy",
    category="type_error",
    capabilities=("type_checking", "static_analysis"),
    languages=frozenset({"python"}),
    executable="mypy",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("error", "high"), ("warning", "medium"), ("note", "info")),
    doc_url="https://mypy.readthedocs.io/",
    notes="mypy 'error' maps to high, 'warning' to medium, 'note' to info.",
)

_TEXT_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+)(?::(?P<col>\d+))?:\s*(?P<sev>error|warning|note):\s*"
    r"(?P<msg>.+?)(?:\s+\[(?P<code>[^\]]+)\])?\s*$"
)


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


class MypyAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, mypy_bin: str = "mypy", broker: BrokerLike = None):
        self.mypy_bin = mypy_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.mypy_bin, "--version"], Path("."), 60)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.mypy_bin, *SPEC.version_args]

    def cache_dir(self) -> Path:
        """Cache directory outside the scanned repository.

        ``--no-incremental`` alone is not enough: mypy still creates
        ``.mypy_cache`` (CACHEDIR.TAG, ``missing_stubs``) inside the target, and a
        scan must never write to the repository it is analysing.
        """
        return Path(tempfile.gettempdir()) / "autofix-os" / "mypy-cache"

    def scan_command(self) -> list[str]:
        return [
            self.mypy_bin,
            "--output",
            "json",
            "--no-incremental",
            "--no-color-output",
            "--cache-dir",
            str(self.cache_dir()),
            ".",
        ]

    # -- parsing -----------------------------------------------------------
    def _finding(
        self,
        repo_path: str,
        *,
        file_path: str | None,
        line: int | None,
        end_line: int | None,
        column: int | None,
        end_column: int | None,
        message: str,
        code: str | None,
        severity: str,
        hint: str | None = None,
        raw: Any = None,
    ) -> dict[str, Any]:
        relative = to_repo_relative(file_path, repo_path)
        return {
            "category": "type_error",
            "rule_id": code or "MYPY",
            "title": message[:400],
            "description": f"{message} (mypy {code or 'no-code'})"[:2000],
            "severity": normalize_severity(severity, default="medium"),
            "confidence": "high",
            "file_path": relative,
            "start_line": line,
            "end_line": end_line or line,
            "start_column": column,
            "end_column": end_column,
            "remediation": hint,
            "evidence": {
                "locator": {"path": relative, "line": line},
                "raw": raw if raw is not None else message,
            },
        }

    def parse_json_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse mypy ``--output json`` (JSON Lines) output."""
        findings: list[dict[str, Any]] = []
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict) or "message" not in item:
                continue
            severity = str(item.get("severity") or "error").lower()
            if severity not in ("error", "warning", "note"):
                continue
            findings.append(
                self._finding(
                    repo_path,
                    file_path=item.get("file"),
                    line=item.get("line"),
                    end_line=item.get("end_line"),
                    column=item.get("column"),
                    end_column=item.get("end_column"),
                    message=str(item.get("message")),
                    code=item.get("code"),
                    severity=severity,
                    hint=item.get("hint"),
                    raw=item,
                )
            )
        return findings

    def parse_text_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse classic ``file:line: severity: message [code]`` output."""
        findings: list[dict[str, Any]] = []
        for line in stdout.splitlines():
            match = _TEXT_RE.match(line.strip())
            if not match or match.group("sev") not in ("error", "warning", "note"):
                continue
            findings.append(
                self._finding(
                    repo_path,
                    file_path=match.group("file"),
                    line=int(match.group("line")),
                    end_line=int(match.group("line")),
                    column=int(match.group("col")) if match.group("col") else None,
                    end_column=None,
                    message=match.group("msg"),
                    code=match.group("code"),
                    severity=match.group("sev"),
                    raw=line,
                )
            )
        return findings

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse either mypy output format, preferring JSON Lines."""
        findings = self.parse_json_output(stdout, repo_path)
        if findings:
            return findings
        return self.parse_text_output(stdout, repo_path)

    # -- execution ---------------------------------------------------------
    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: dict[str, float] | None = None,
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

        cwd = Path(repo_path)
        res = _run(self.broker, command, cwd, timeout)
        common: dict[str, Any] = {
            "version": self.version,
            "duration_seconds": res.duration_seconds,
            "exit_code": res.exit_code,
            "command": command,
            "raw_stdout": res.stdout or "",
            "raw_stderr": res.stderr or "",
        }
        if res.timed_out:
            return failure_result(
                self.name,
                status=ScannerStatus.TIMED_OUT,
                error=f"mypy exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        if res.exit_code not in (0, 1):
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or first_line(res.stdout) or f"mypy exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )

        findings = self.parse_output(res.stdout or "", repo_path)
        return ScannerResult(
            scanner_name=self.name,
            scanner_version=self.version,
            status=ScannerStatus.COMPLETED.value,
            findings=findings,
            duration_seconds=res.duration_seconds,
            exit_code=res.exit_code,
            command=command,
            raw_stdout=res.stdout or "",
            raw_stderr=res.stderr or "",
            parser_version=PARSER_CONTRACT_VERSION,
            capabilities=SPEC.capabilities,
        )


MypyScanner = MypyAdapter
