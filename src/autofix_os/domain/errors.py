"""Domain errors taxonomy for AutoFix OS."""

from __future__ import annotations

from autofix_os.domain.exit_codes import ExitCode


class AutoFixError(Exception):
    """Base domain exception with associated standard exit code."""
    exit_code: ExitCode = ExitCode.INTERNAL_ERROR

    def __init__(self, message: str, exit_code: ExitCode | None = None) -> None:
        super().__init__(message)
        if exit_code is not None:
            self.exit_code = exit_code


class ConfigurationError(AutoFixError):
    exit_code = ExitCode.INVALID_ARGUMENTS_OR_CONFIG


class PolicyViolationError(AutoFixError):
    exit_code = ExitCode.POLICY_VIOLATION


class ScannerFailureError(AutoFixError):
    exit_code = ExitCode.SCANNER_OR_CHECK_FAILURE


class VerificationFailureError(AutoFixError):
    exit_code = ExitCode.REPAIR_UNVERIFIED_OR_REJECTED


class OperationCancelledError(AutoFixError):
    exit_code = ExitCode.CANCELLED_OR_DEADLINE_EXCEEDED


class AuthenticationError(AutoFixError):
    exit_code = ExitCode.AUTH_OR_PROVIDER_FAILURE


class RepositoryError(AutoFixError):
    # A bad target is operator input, not a crash: exit 2 tells them to fix the
    # argument instead of hunting a traceback.
    exit_code = ExitCode.INVALID_ARGUMENTS_OR_CONFIG


class SandboxError(AutoFixError):
    # A refused sandbox is its own outcome, not an internal fault: exit 9 tells
    # the operator that the isolation they asked for is unavailable, instead of
    # hiding it behind a generic crash.
    exit_code = ExitCode.SANDBOX_OR_PERMISSION_UNAVAILABLE
