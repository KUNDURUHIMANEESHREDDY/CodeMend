"""Verification package."""

from autofix_os.verification.gate import (
    CheckResult,
    VerificationReport,
    evaluate,
    run_command_check,
)

__all__ = ["CheckResult", "VerificationReport", "evaluate", "run_command_check"]