"""Verification gate: runs checks and computes overall status."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from autofix_os.scanners.broker import run_command


@dataclass
class CheckResult:
    check_type: str
    command: str | None
    status: str  # passed/failed/skipped/inconclusive
    exit_code: int | None = None
    duration_seconds: float = 0.0
    output: str = ""
    required: bool = True
    #: Spec 14.1 (``verification_results``): what the same check found against
    #: the pristine base tree and against the candidate, so "pre-existing" is
    #: distinguishable from "candidate regression" after the fact.
    baseline_result: str | None = None
    candidate_result: str | None = None


@dataclass
class VerificationReport:
    overall: str  # verified/partially_verified/rejected/inconclusive
    checks: list[CheckResult] = field(default_factory=list)


def run_command_check(check_type: str, command: list[str], cwd: Path, required: bool = True, timeout: int = 300) -> CheckResult:
    res = run_command(command, cwd=cwd, timeout=timeout)
    status = "passed" if res.exit_code == 0 and not res.timed_out else "failed"
    if res.timed_out:
        status = "failed"
    return CheckResult(
        check_type=check_type,
        command=" ".join(command),
        status=status,
        exit_code=res.exit_code,
        duration_seconds=res.duration_seconds,
        output=res.stdout + res.stderr,
        required=required,
    )


def evaluate(checks: list[CheckResult]) -> str:
    """Evaluate a verification matrix against the strict gate rules.

    ``not_applicable`` is distinct from ``skipped``: it means the check was
    evaluated and genuinely has no meaning for this repair (for example a
    Python syntax check on a documentation-only patch). It may coexist with a
    verified outcome. A required ``skipped`` or ``inconclusive`` check never
    yields verified.
    """
    if not checks:
        return "inconclusive"
    required = [c for c in checks if c.required]
    if not required:
        return "inconclusive"
    if any(c.status == "failed" for c in checks):
        return "rejected"
    if any(c.status in ("skipped", "inconclusive") for c in required):
        return "inconclusive"
    if any(c.status in ("skipped", "inconclusive") for c in checks if not c.required):
        return "partially_verified"
    if all(c.status in ("passed", "not_applicable") for c in required):
        return "verified"
    return "inconclusive"