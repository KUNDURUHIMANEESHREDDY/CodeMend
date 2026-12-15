"""Context-local seam that routes scanner tools through the sandbox.

Scanner tools are the operator's own binaries, and they used to run on the
host no matter what ``sandbox.runtime`` said. The seam makes them follow the
same runtime decision as the rest of the repository-controlled work, and it
is deliberately *context-local*: the scope sets it on entry and resets it on
exit, so a scan that follows a repair in the same process is back on the host
path instead of silently running against a broker that is gone.

This module imports nothing from :mod:`autofix_os.scanners`: the scanner
choke point imports *this* module, so the dependency runs one way only.
"""

from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from autofix_os.domain.errors import SandboxError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from autofix_os.sandbox.executor import SandboxExecutor
    from autofix_os.scanners.broker import ExecutionResult

#: The runtime name that means "the host" (the documented trusted-local mode).
PROCESS_RUNTIME = "process"


@runtime_checkable
class ScannerBroker(Protocol):
    """The execution contract the scanner choke point needs.

    The result is the broker's own result object; it is structurally the
    :class:`autofix_os.scanners.broker.ExecutionResult`, but this module must
    not import the scanner package (that would be a cycle).

    ``max_output_bytes`` is the caller's output cap. It is part of the
    contract because the operator's setting must apply on the container path
    exactly as it does on the host path: a container that cuts a report at a
    default the operator never chose turns a healthy tool into a malformed
    report.
    """

    def run_command(
        self,
        command: list[str],
        cwd: Path,
        timeout: int = 300,
        *,
        max_output_bytes: int | None = None,
        **kwargs: Any,
    ) -> ExecutionResult: ...


#: The broker scanner tools must use in the current context, if any.
_ACTIVE_BROKER: contextvars.ContextVar[ScannerBroker | None] = contextvars.ContextVar(
    "autofix_scanner_broker", default=None
)

#: Whether a sandbox runtime is in force in the current context.
_SANDBOX_REQUIRED: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "autofix_sandbox_required", default=False
)


def scanner_seam() -> ScannerBroker | None:
    """The broker scanner tools must use in this context, if any."""
    return _ACTIVE_BROKER.get()


def sandbox_seam_required() -> bool:
    """True when a sandbox runtime is in force in this context."""
    return _SANDBOX_REQUIRED.get()


def require_scanner_seam() -> ScannerBroker | None:
    """The active broker, or a refusal.

    A sandbox runtime in force without a seam is a refusal, never a silent
    fallback to the host: the operator asked for isolation, and a scan that
    quietly ran its tools on the host would look clean because the tools ran
    somewhere else entirely.
    """
    broker = scanner_seam()
    if broker is None and sandbox_seam_required():
        raise SandboxError(
            "Refusing to run a scanner tool on the host: a sandbox runtime is in "
            "force but no scanner seam is active. The seam must wrap the whole "
            "operation that runs the scanner."
        )
    return broker


@contextmanager
def scanner_seam_scope(
    executor: SandboxExecutor | None, *, required: bool | None = None
) -> Iterator[ScannerBroker | None]:
    """Route scanner tools through *executor* for the duration of the block.

    The scope is context-local: the broker is set on entry and reset on exit,
    including when the block raises, so nothing leaks into a later operation
    in the same process.

    A trusted-local (``process``) executor installs no broker: the host path
    *is* the documented behaviour for that runtime. Any other runtime gets
    the container broker, and ``required`` can be forced on for a runtime
    that must not fall back to the host.
    """
    runtime = str(getattr(executor, "runtime", "") or "")
    sandboxed = executor is not None and runtime != PROCESS_RUNTIME
    broker: ScannerBroker | None = None
    if executor is not None and runtime != PROCESS_RUNTIME:
        # Imported here, not at module level: the executor module imports
        # the scanner broker, which imports this module.
        from autofix_os.sandbox.executor import ExecutorScannerBroker

        broker = ExecutorScannerBroker(executor)
    need = sandboxed if required is None else bool(required)
    broker_token = _ACTIVE_BROKER.set(broker)
    required_token = _SANDBOX_REQUIRED.set(need)
    try:
        yield broker
    finally:
        _ACTIVE_BROKER.reset(broker_token)
        _SANDBOX_REQUIRED.reset(required_token)
