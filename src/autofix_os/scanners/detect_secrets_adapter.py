"""detect-secrets adapter -- real secret scanning (Phase 2 matrix).

Verified against ``detect-secrets 1.5.0`` (Yelp):

* ``detect-secrets scan --all-files --exclude-files <regex> ...``
* **exit code is always 0**, findings or not -- the parser must never treat
  "exit 0" as "clean"; the parsed result is the only source of truth.
* JSON shape: ``{"version", "plugins_used", "filters_used", "generated_at",
  "results": {"<path>": [{"type", "filename", "hashed_secret", "is_verified",
  "line_number"}]}}``
* detect-secrets reports a **hash** of the secret, never the value, so evidence
  stored here cannot leak a live credential. Tool caches
  (``.mypy_cache``, ``.ruff_cache``) are excluded explicitly: by default the
  scanner flags their ``CACHEDIR.TAG`` marker files, which are not repository
  secrets.

Rule ids are derived from detector names (``DS_AWS_ACCESS_KEY``) so they stay
stable across runs, and findings are language-agnostic.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from autofix_os.scanners.adapter import (
    PARSER_CONTRACT_VERSION,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    first_line,
    to_repo_relative,
)
from autofix_os.scanners.broker import BrokerLike, ExecutionResult, run_via_broker
from autofix_os.scanners.matrix import DEFAULT_EXCLUDED_DIRS, applicability_reason

SPEC = ScannerSpec(
    scanner_id="detect-secrets",
    display_name="detect-secrets",
    category="secret",
    capabilities=("secret_detection", "working_tree"),
    languages=frozenset(),  # language-agnostic
    executable="detect-secrets",
    version_args=("--version",),
    requires_network=False,
    severity_map=(("verified", "high"), ("unverified", "high")),
    doc_url="https://github.com/Yelp/detect-secrets",
    notes="Always exits 0; status is decided from parsed output alone. "
    "Evidence stores the detector name and secret hash, never the secret.",
)

_SLUG_RE = re.compile(r"[^A-Za-z0-9]+")


def _run(broker: BrokerLike, command: list[str], cwd: Path, timeout: int) -> ExecutionResult:
    """Dispatch *command* through the injected broker, else the default runner."""
    return run_via_broker(broker, command, cwd, timeout)


def slugify_detector(name: str) -> str:
    """``"AWS Access Key"`` -> ``"AWS_ACCESS_KEY"``."""
    return _SLUG_RE.sub("_", name).strip("_").upper() or "SECRET"


def excluded_dirs_regex(dirs: tuple[str, ...] = DEFAULT_EXCLUDED_DIRS) -> str:
    """One alternation regex matching any excluded directory segment."""
    escaped = [re.escape(d) for d in dirs]
    return r"(^|[\\/])(" + "|".join(escaped) + r")([\\/]|$)"


class DetectSecretsAdapter:
    name = SPEC.scanner_id
    spec = SPEC

    def __init__(self, detect_secrets_bin: str = "detect-secrets", broker: BrokerLike = None):
        self.detect_secrets_bin = detect_secrets_bin
        self.broker = broker
        self.version: str | None = None

    def is_available(self) -> bool:
        res = _run(self.broker, [self.detect_secrets_bin, "--version"], Path("."), 120)
        if res.exit_code != 0:
            return False
        self.version = (res.stdout or res.stderr).strip() or None
        return True

    def version_command(self) -> list[str]:
        return [self.detect_secrets_bin, *SPEC.version_args]

    def scan_command(self) -> list[str]:
        return [
            self.detect_secrets_bin,
            "scan",
            "--all-files",
            "--exclude-files",
            excluded_dirs_regex(),
        ]

    def parse_output(self, stdout: str, repo_path: str) -> list[dict[str, Any]]:
        """Parse a detect-secrets scan document into normalized finding dicts."""
        text = (stdout or "").strip()
        if not text:
            return []
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("unexpected detect-secrets output shape (expected a JSON object)")
        results = data.get("results")
        if results is None:
            results = {}
        if not isinstance(results, dict):
            raise ValueError("unexpected detect-secrets 'results' shape (expected an object)")

        excluded = {d.lower() for d in DEFAULT_EXCLUDED_DIRS}
        findings: list[dict[str, Any]] = []
        for raw_path, entries in results.items():
            relative = to_repo_relative(str(raw_path), repo_path)
            if relative is None:
                continue
            segments = {seg.lower() for seg in relative.split("/")}
            if segments & excluded:
                continue
            for entry in entries or []:
                if not isinstance(entry, dict):
                    continue
                detector = str(entry.get("type") or "Secret")
                line = entry.get("line_number")
                verified = bool(entry.get("is_verified"))
                rule_id = f"DS_{slugify_detector(detector)}"
                findings.append(
                    {
                        "category": "secret",
                        "rule_id": rule_id,
                        "title": f"Potential secret detected ({detector})"[:400],
                        "description": (
                            f"A {detector} pattern matched. The value is not stored or printed; "
                            "verify and rotate the credential if real."
                        ),
                        "severity": "high",
                        "confidence": "high" if verified else "medium",
                        "file_path": relative,
                        "start_line": line,
                        "end_line": line,
                        "symbol": detector,
                        "remediation": "Rotate the credential and remove it from history if it is real.",
                        "evidence": {
                            "locator": {"path": relative, "line": line},
                            "detector": detector,
                            "hashed_secret": entry.get("hashed_secret"),
                            "is_verified": verified,
                        },
                    }
                )
        findings.sort(key=lambda f: (str(f.get("file_path")), f.get("start_line") or 0, str(f.get("rule_id"))))
        return findings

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
                error=f"detect-secrets exceeded the {timeout}s budget",
                reason="timeout",
                **common,
            )
        # detect-secrets exits 0 whether or not it found anything; a non-zero
        # exit is therefore always an error (bad flags, unreadable tree, crash).
        if res.exit_code != 0:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=first_line(res.stderr) or f"detect-secrets exited with code {res.exit_code}",
                reason="nonzero-exit",
                **common,
            )
        try:
            findings = self.parse_output(res.stdout or "", repo_path)
        except (json.JSONDecodeError, ValueError) as exc:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"unparsable detect-secrets JSON output: {exc}",
                reason="malformed-output",
                **common,
            )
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


DetectSecretsScanner = DetectSecretsAdapter
