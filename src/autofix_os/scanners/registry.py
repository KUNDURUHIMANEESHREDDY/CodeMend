"""Scanner registry: the single place adapters are constructed and selected.

``default_scanners()`` returns every registered adapter (used by the legacy HTTP
control plane, which runs the full set). The CLI path goes through
:func:`select_scanners`, which applies the configured enable list and the
capability matrix, and reports -- never silently drops -- anything it cannot run.

Construction is also the plug-in load boundary: every adapter is wrapped in a
:class:`ContractedAdapter`, which verifies the runtime contract once and turns a
broken plug-in into an explicit failure result instead of a clean scan.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Mapping
from typing import Any

from autofix_os.scanners.adapter import (
    ScannerContractError,
    ScannerResult,
    ScannerSpec,
    ScannerStatus,
    failure_result,
    validate_scanner_result,
    verify_scanner_plugin,
)
from autofix_os.scanners.bandit_adapter import BanditAdapter
from autofix_os.scanners.checkov_adapter import CheckovAdapter
from autofix_os.scanners.detect_secrets_adapter import DetectSecretsAdapter
from autofix_os.scanners.eslint_adapter import EslintAdapter
from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter
from autofix_os.scanners.mypy_adapter import MypyAdapter
from autofix_os.scanners.osv_adapter import OSVScannerAdapter
from autofix_os.scanners.pip_audit_adapter import PipAuditAdapter
from autofix_os.scanners.pyright_adapter import PyrightAdapter
from autofix_os.scanners.ruff_adapter import RuffAdapter
from autofix_os.scanners.secrets_adapter import SecretsAdapter
from autofix_os.scanners.semgrep_adapter import SemgrepAdapter
from autofix_os.scanners.trivy_adapter import TrivyAdapter
from autofix_os.scanners.tsc_adapter import TscAdapter

#: Adapter classes by stable scanner id. Matrix scanners come first.
SCANNER_REGISTRY: dict[str, type] = {
    "ruff": RuffAdapter,
    "mypy": MypyAdapter,
    "bandit": BanditAdapter,
    "pip-audit": PipAuditAdapter,
    "detect-secrets": DetectSecretsAdapter,
    # experimental (registered, not part of the validated matrix)
    "secrets-regex": SecretsAdapter,
    "semgrep": SemgrepAdapter,
    "gitleaks": GitleaksAdapter,
    "trivy": TrivyAdapter,
    "checkov": CheckovAdapter,
    "pyright": PyrightAdapter,
    "osv-scanner": OSVScannerAdapter,
    "eslint": EslintAdapter,
    "tsc": TscAdapter,
}

#: Historical alias: the default config used to name the OSV adapter "osv".
SCANNER_ALIASES: dict[str, str] = {
    "osv": "osv-scanner",
    "detect_secrets": "detect-secrets",
    "pip_audit": "pip-audit",
    "gitleaks-scan": "gitleaks",
    "secrets": "secrets-regex",
}

logger = logging.getLogger(__name__)


class ContractedAdapter:
    """Adapter wrapper that enforces the scanner plug-in contract.

    A refused plug-in stays in the adapter list -- dropping it would hide a
    coverage gap -- but every ``run`` answers with an explicit failure, so one
    broken plug-in cannot abort the scan, suppress another plug-in's findings or
    read as a clean result.
    """

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter
        declared_name = getattr(adapter, "name", None)
        self.name: str = (
            declared_name
            if isinstance(declared_name, str) and declared_name.strip()
            else type(adapter).__name__
        )
        declared_spec = getattr(adapter, "spec", None)
        self.spec: ScannerSpec | None = (
            declared_spec if isinstance(declared_spec, ScannerSpec) else None
        )
        self.contract_error: str | None = None
        try:
            verify_scanner_plugin(adapter)
        except ScannerContractError as exc:
            self.contract_error = str(exc)
            logger.warning("%s", exc)

    def is_available(self) -> bool:
        """Availability of the wrapped plug-in; a refused plug-in is unavailable."""
        if self.contract_error is not None:
            return False
        check = getattr(self._adapter, "is_available", None)
        if not callable(check):
            return True
        try:
            return bool(check())
        except Exception as exc:  # a broken probe must not abort a scan
            logger.warning(
                "scanner plug-in '%s' is_available() raised %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        """Run the plug-in, converting every contract violation into a failure."""
        if self.contract_error is not None:
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=self.contract_error,
                reason="plugin-contract",
            )
        try:
            result = self._adapter.run(repo_path, timeout=timeout, languages=languages)
            return validate_scanner_result(result, expected_name=self.name)
        except ScannerContractError as exc:
            logger.warning("%s", exc)
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=str(exc),
                reason="invalid-result",
            )
        except Exception as exc:  # a plug-in bug must not abort the whole scan
            logger.warning(
                "scanner plug-in '%s' raised %s: %s", self.name, type(exc).__name__, exc
            )
            return failure_result(
                self.name,
                status=ScannerStatus.FAILED,
                error=f"adapter raised {type(exc).__name__}: {exc}",
                reason="adapter-exception",
            )

    def __getattr__(self, attribute: str) -> Any:
        """Delegate adapter-specific members (``version``, ``broker``, ...)."""
        if attribute == "_adapter":
            raise AttributeError(attribute)
        return getattr(self._adapter, attribute)


def canonical_scanner_id(scanner_id: str) -> str:
    """Resolve aliases to the registered scanner id."""
    key = str(scanner_id).strip().lower()
    return SCANNER_ALIASES.get(key, key)


def known_scanner_ids() -> list[str]:
    return list(SCANNER_REGISTRY)


def unknown_scanner_ids(configured: list[str]) -> list[str]:
    """Configured names that resolve to no adapter (invalid configuration)."""
    return [name for name in configured if canonical_scanner_id(name) not in SCANNER_REGISTRY]


def spec_for(scanner_id: str) -> ScannerSpec | None:
    """Declared spec of a registered scanner, if it declares one."""
    adapter_class = SCANNER_REGISTRY.get(canonical_scanner_id(scanner_id))
    if adapter_class is None:
        return None
    spec = getattr(adapter_class, "spec", None)
    return spec if isinstance(spec, ScannerSpec) else None


def default_scanners() -> list[Any]:
    """Every registered adapter, matrix scanners first."""
    return [
        ContractedAdapter(_build_adapter(adapter_class))
        for adapter_class in SCANNER_REGISTRY.values()
    ]


def get_scanners() -> list[Any]:
    return default_scanners()


def build_scanners() -> list[Any]:
    return default_scanners()


def build_scanner(
    scanner_id: str,
    tool_paths: dict[str, str] | None = None,
    max_output_bytes: int | None = None,
) -> Any:
    """Construct one adapter, applying a configured executable override.

    ``max_output_bytes`` is the operator's output cap for a scanner report. It
    is passed to the adapters that accept it; an adapter that does not (a
    scanner whose report is bounded by the tool itself) keeps its own default.
    """
    canonical = canonical_scanner_id(scanner_id)
    adapter_class = SCANNER_REGISTRY.get(canonical)
    if adapter_class is None:
        raise KeyError(f"unknown scanner id: {scanner_id}")
    spec = getattr(adapter_class, "spec", None)
    executable = None
    if isinstance(spec, ScannerSpec):
        executable = (tool_paths or {}).get(canonical) or (tool_paths or {}).get(spec.executable)
    return ContractedAdapter(
        _build_adapter(adapter_class, executable, max_output_bytes=max_output_bytes)
    )


def _build_adapter(
    adapter_class: type,
    executable: str | None = None,
    max_output_bytes: int | None = None,
) -> Any:
    """Instantiate *adapter_class* with the configured executable override.

    The scanner tools follow the operator's ``sandbox.runtime`` decision
    through the context-local seam (:mod:`autofix_os.sandbox.seam`): the
    sandbox image (``docker/sandbox-image/Dockerfile``, image
    ``autofix-sandbox:scanner-tools``) carries the scanner tools, so a
    scanner run inside the container is a real run of them. A tool the image
    does not carry is reported as unavailable, never as a clean result.
    """
    parameters = inspect.signature(adapter_class).parameters
    kwargs: dict[str, Any] = {}
    if executable:
        for name in parameters:
            if name.endswith("_bin"):
                kwargs[name] = executable
                break
    if max_output_bytes is not None and "max_output_bytes" in parameters:
        kwargs["max_output_bytes"] = max_output_bytes
    return adapter_class(**kwargs)


def select_scanners(
    enabled: list[str],
    tool_paths: dict[str, str] | None = None,
    max_output_bytes: int | None = None,
) -> tuple[list[Any], list[str]]:
    """Build the adapters named in *enabled*.

    Returns ``(adapters, unknown_ids)``: unknown ids are reported to the caller so
    the run fails with a clear configuration error instead of silently scanning
    with fewer tools than the operator asked for (the historical ``osv`` bug).
    """
    adapters: list[Any] = []
    seen: set[str] = set()
    unknown: list[str] = []
    for name in enabled:
        canonical = canonical_scanner_id(name)
        if canonical not in SCANNER_REGISTRY:
            unknown.append(name)
            continue
        if canonical in seen:
            continue
        seen.add(canonical)
        adapters.append(build_scanner(canonical, tool_paths, max_output_bytes))
    return adapters, unknown
