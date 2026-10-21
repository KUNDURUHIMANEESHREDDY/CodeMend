"""Scanner adapter contract for AutoFix OS (Phase 2).

This module is the *frozen seam* between the detection engine and every scanner
implementation. Adapters must not re-invent status semantics, severity mapping,
path normalisation or evidence shapes; they declare a :class:`ScannerSpec` and
return a :class:`ScannerResult`.

Status vocabulary (spec section 5.2 -- "unsupported, skipped, timed-out, failed,
and successful-empty-result states"):

============================  ==========================================  ==========
status                        meaning                                     failure?
============================  ==========================================  ==========
``completed``                 tool ran; ``findings`` may be empty (a       no
                              successful-empty result is *clean for
                              that scanner*, never "the repo is clean")
``not_installed``             executable missing                          yes
``unsupported``               tool present but not applicable to this     no
                              project (e.g. no Python sources)
``skipped``                   not requested for this run                  no
``timed_out``                 exceeded the budget                         yes
``failed``                    non-zero exit, unparsable output, crash     yes
============================  ==========================================  ==========

Only ``completed`` means a scanner actually produced a result. Anything else is
"did not run" and must be reported as such -- a scanner failure must never be
interpreted as a clean scan.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PureWindowsPath
from typing import Any, Protocol, runtime_checkable

#: Bumped whenever parsing/normalisation semantics change, so stored evidence
#: can be interpreted against the parser that produced it.
PARSER_CONTRACT_VERSION = "phase2.scanner.v1"

#: The reason a report that the runner cut is failed with. It is not
#: "malformed-output": the tool printed a valid report and the output cap
#: cut it, so blaming the tool would be a wrong diagnosis.
TRUNCATED_OUTPUT_REASON = "truncated-output"


def truncated_output_error(max_output_bytes: int) -> str:
    """The message for a report the runner cut at the output cap.

    The cap is named so the operator can see which limit applied and raise
    ``scanners.max_output_bytes`` instead of guessing.
    """
    return (
        f"the report was truncated at the {max_output_bytes}-byte output cap, so it "
        "could not be parsed; raise scanners.max_output_bytes to keep the whole report"
    )


class ScannerStatus(StrEnum):
    """The only legal scanner outcomes."""

    COMPLETED = "completed"
    NOT_INSTALLED = "not_installed"
    UNSUPPORTED = "unsupported"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"
    FAILED = "failed"


#: A scanner in one of these states did not produce a trustworthy result and
#: makes a run incomplete. ``unsupported``/``skipped`` are *not* failures --
#: there was nothing to analyse / nothing was asked -- but they are still
#: distinct from a clean result and must be reported.
FAILURE_STATUSES: frozenset[str] = frozenset(
    {
        ScannerStatus.NOT_INSTALLED.value,
        ScannerStatus.TIMED_OUT.value,
        ScannerStatus.FAILED.value,
    }
)

#: Statuses in which the scanner did not run to completion.
NOT_RUN_STATUSES: frozenset[str] = frozenset(
    {
        ScannerStatus.NOT_INSTALLED.value,
        ScannerStatus.UNSUPPORTED.value,
        ScannerStatus.SKIPPED.value,
        ScannerStatus.TIMED_OUT.value,
        ScannerStatus.FAILED.value,
    }
)

#: The single status that means "the tool executed".
RAN_STATUS = ScannerStatus.COMPLETED.value

SEVERITY_ORDER: tuple[str, ...] = ("info", "low", "medium", "high", "critical")
CONFIDENCE_ORDER: tuple[str, ...] = ("low", "medium", "high")

#: Categories the detection engine understands. Adapters must pick from these.
FINDING_CATEGORIES: frozenset[str] = frozenset(
    {
        "code_quality",
        "lint",
        "formatting",
        "type_error",
        "security",
        "dependency",
        "secret",
        "iac",
        "configuration",
        "test",
        "runtime",
        "performance",
    }
)


def is_failure(status: str) -> bool:
    """True when *status* means the scanner failed to produce a result."""
    return str(status) in FAILURE_STATUSES


def produced_result(status: str) -> bool:
    """True only for a completed run (which may legitimately contain no findings)."""
    return str(status) == RAN_STATUS


def severity_rank(severity: str | None) -> int:
    """Index of *severity* in :data:`SEVERITY_ORDER` (-1 when unknown)."""
    try:
        return SEVERITY_ORDER.index((severity or "").strip().lower())
    except ValueError:
        return -1


def normalize_severity(value: Any, default: str = "medium") -> str:
    """Coerce a scanner-reported severity onto the AutoFix scale."""
    text = str(value or "").strip().lower()
    aliases = {
        "critical": "critical",
        "blocker": "critical",
        "high": "high",
        "error": "high",
        "major": "high",
        "medium": "medium",
        "moderate": "medium",
        "warning": "medium",
        "warn": "medium",
        "low": "low",
        "minor": "low",
        "info": "info",
        "informational": "info",
        "note": "info",
        "unknown": default,
        "undefined": default,
    }
    return aliases.get(text, default)


def normalize_confidence(value: Any, default: str = "medium") -> str:
    """Coerce a scanner-reported confidence onto the AutoFix scale."""
    text = str(value or "").strip().lower()
    aliases = {
        "high": "high",
        "certain": "high",
        "medium": "medium",
        "moderate": "medium",
        "low": "low",
        "undefined": default,
        "unknown": default,
    }
    return aliases.get(text, default)


def to_repo_relative(path: str | None, root: Path | str) -> str | None:
    """Normalise a scanner-reported path to a repo-relative POSIX path.

    Fingerprints must be stable across machines, so absolute paths are never
    stored. A path outside *root* falls back to its basename so no
    machine-specific prefix can leak into a fingerprint.
    """
    if not path:
        return None
    cleaned = str(path).strip().strip('"')
    if not cleaned:
        return None
    if cleaned.startswith(".\\") or cleaned.startswith("./"):
        cleaned = cleaned[2:]
    candidate = Path(cleaned)
    try:
        if candidate.is_absolute():
            relative = candidate.resolve().relative_to(Path(root).resolve())
            cleaned = str(relative)
        elif PureWindowsPath(cleaned).is_absolute():
            # A Windows path reported by a scanner, read on a POSIX host:
            # Path() does not treat it as absolute, so it would be stored
            # verbatim and the machine-specific prefix would leak into the
            # fingerprint. It is outside the root either way, so it falls
            # back to the file name, as the absolute branch does.
            cleaned = PureWindowsPath(cleaned).name
        elif cleaned.startswith("/"):
            # A root-anchored POSIX path that Path() does not treat as absolute
            # (Windows): scanners such as checkov report "/Dockerfile" for a file
            # at the repository root, so the leading slash is not meaningful.
            cleaned = cleaned.lstrip("/")
    except (ValueError, OSError):
        cleaned = candidate.name
    return cleaned.replace("\\", "/")


def first_line(text: str | None, limit: int = 400) -> str | None:
    """Bounded single-line excerpt used for error strings."""
    if not text:
        return None
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line[:limit] or None


@dataclass(frozen=True)
class ScannerSpec:
    """Declared contract of one scanner adapter (spec section 5.2)."""

    scanner_id: str
    display_name: str
    category: str
    capabilities: tuple[str, ...] = ()
    languages: frozenset[str] = frozenset()
    executable: str = ""
    version_args: tuple[str, ...] = ("--version",)
    requires_network: bool = False
    timeout_seconds: int = 300
    max_output_bytes: int = 10_000_000
    parser_version: str = PARSER_CONTRACT_VERSION
    #: True when this adapter is validated end-to-end against the real tool and
    #: is part of the declared Phase 2 support matrix.
    supported: bool = True
    #: Human-readable severity/confidence mapping applied by the adapter.
    severity_map: tuple[tuple[str, str], ...] = ()
    #: File globs the adapter needs before it is applicable at all.
    requires_files: tuple[str, ...] = ()
    doc_url: str = ""
    notes: str = ""

    def applies_to_languages(self, languages: Mapping[str, Any] | None) -> bool:
        """True when at least one declared language is present in the project.

        An adapter that declares no languages (secret scanners, for example) is
        language-agnostic and always applicable.
        """
        if not self.languages:
            return True
        if not languages:
            return False
        present = {str(k).lower() for k in languages}
        return bool(present & {lang.lower() for lang in self.languages})

    def to_dict(self) -> dict[str, Any]:
        return {
            "scanner_id": self.scanner_id,
            "display_name": self.display_name,
            "category": self.category,
            "capabilities": list(self.capabilities),
            "languages": sorted(self.languages),
            "executable": self.executable,
            "requires_network": self.requires_network,
            "timeout_seconds": self.timeout_seconds,
            "max_output_bytes": self.max_output_bytes,
            "parser_version": self.parser_version,
            "supported": self.supported,
            "severity_map": [list(pair) for pair in self.severity_map],
            "requires_files": list(self.requires_files),
            "doc_url": self.doc_url,
            "notes": self.notes,
        }


@dataclass
class ScannerResult:
    """Outcome of one adapter invocation, including its evidence trail."""

    scanner_name: str
    scanner_version: str | None = None
    status: str = RAN_STATUS
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    duration_seconds: float | None = None
    exit_code: int | None = None
    #: argv actually executed; redacted before it is persisted.
    command: list[str] = field(default_factory=list)
    #: Raw tool output, kept so a report can be backed by stored evidence.
    raw_stdout: str = ""
    raw_stderr: str = ""
    parser_version: str = PARSER_CONTRACT_VERSION
    capabilities: tuple[str, ...] = ()
    #: Why the scanner did not run (unsupported/skipped/not_installed/failure).
    reason: str | None = None

    @property
    def scanner_id(self) -> str:
        return self.scanner_name

    @property
    def is_failure(self) -> bool:
        return is_failure(self.status)

    @property
    def is_clean(self) -> bool:
        """True only when the tool ran and reported nothing."""
        return produced_result(self.status) and not self.findings

    @property
    def finding_count(self) -> int:
        return len(self.findings)

    def to_metadata(self) -> dict[str, Any]:
        """Command/exit/duration metadata for the evidence trail (no raw output)."""
        return {
            "scanner_name": self.scanner_name,
            "scanner_version": self.scanner_version,
            "status": self.status,
            "exit_code": self.exit_code,
            "duration_seconds": self.duration_seconds,
            "command": list(self.command),
            "parser_version": self.parser_version,
            "capabilities": list(self.capabilities),
            "findings_count": len(self.findings),
            "reason": self.reason,
            "error": self.error,
        }


@runtime_checkable
class ScannerAdapter(Protocol):
    """Every scanner adapter exposes an id, a declared spec and a ``run``."""

    name: str
    spec: ScannerSpec

    def is_available(self) -> bool: ...

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult: ...


def failure_result(
    scanner_name: str,
    *,
    status: str,
    error: str | None,
    version: str | None = None,
    duration_seconds: float | None = None,
    exit_code: int | None = None,
    command: Sequence[str] | None = None,
    raw_stdout: str = "",
    raw_stderr: str = "",
    reason: str | None = None,
) -> ScannerResult:
    """Convenience constructor for every non-``completed`` outcome."""
    return ScannerResult(
        scanner_name=scanner_name,
        scanner_version=version,
        status=status,
        findings=[],
        error=error,
        duration_seconds=duration_seconds,
        exit_code=exit_code,
        command=list(command or []),
        raw_stdout=raw_stdout,
        raw_stderr=raw_stderr,
        reason=reason,
    )


#: Finding fields that must be text (or absent) for downstream normalisation.
_FINDING_TEXT_FIELDS: tuple[str, ...] = ("title", "description", "file_path")

#: Finding fields that must be line/column integers (or absent).
_FINDING_INT_FIELDS: tuple[str, ...] = ("start_line", "end_line", "start_column", "end_column")


class ScannerContractError(Exception):
    """A scanner plug-in does not satisfy the runtime adapter contract.

    Plug-ins are trusted only through these checks: a typing.Protocol is erased at
    runtime, so a third-party adapter with a missing member, a foreign parser
    contract or a malformed :class:`ScannerResult` must be refused rather than
    normalised into findings or mistaken for a clean scan.
    """

    def __init__(self, scanner: str, issue: str) -> None:
        self.scanner = scanner
        self.issue = issue
        super().__init__(f"scanner plug-in '{scanner}' rejected: {issue}")


class ParserContractMismatch(ScannerContractError):
    """A plug-in was built against a different parser contract than this core."""

    def __init__(self, scanner: str, expected_version: str, actual_version: str) -> None:
        self.expected_version = expected_version
        self.actual_version = actual_version
        super().__init__(
            scanner,
            f"declares parser contract version {actual_version!r}, "
            f"core expects {expected_version!r}",
        )


def declared_parser_version(plugin: Any) -> Any:
    """Parser contract version declared by *plugin* (``spec`` first)."""
    spec = getattr(plugin, "spec", None)
    if isinstance(spec, ScannerSpec):
        return spec.parser_version
    return getattr(plugin, "parser_version", None)


def verify_scanner_plugin(plugin: Any) -> None:
    """Refuse *plugin* unless it exposes the runtime adapter contract.

    Checked members: a non-empty string ``name`` matching ``spec.scanner_id``, a
    :class:`ScannerSpec` carrying the parser contract version, a ``version``
    attribute or method, an applicability check (``is_applicable`` or the
    established ``is_available``) and ``run``. A stale parser contract raises
    :class:`ParserContractMismatch` naming both versions.
    """
    name = getattr(plugin, "name", None)
    if not isinstance(name, str) or not name.strip():
        raise ScannerContractError(_contract_name(plugin), "missing a non-empty string 'name'")
    spec = getattr(plugin, "spec", None)
    if not isinstance(spec, ScannerSpec):
        raise ScannerContractError(name, "missing a ScannerSpec 'spec'")
    if spec.scanner_id != name:
        raise ScannerContractError(
            name, f"spec.scanner_id {spec.scanner_id!r} does not match 'name'"
        )
    declared = declared_parser_version(plugin)
    if not isinstance(declared, str) or not declared:
        raise ScannerContractError(name, "does not declare a parser contract version")
    if declared != PARSER_CONTRACT_VERSION:
        raise ParserContractMismatch(name, PARSER_CONTRACT_VERSION, declared)
    if not hasattr(plugin, "version"):
        raise ScannerContractError(name, "missing 'version' (a method, string or None)")
    version = plugin.version
    if not callable(version) and not (version is None or isinstance(version, str)):
        raise ScannerContractError(
            name, f"'version' is {type(version).__name__}; expected a callable, str or None"
        )
    if not (
        callable(getattr(plugin, "is_applicable", None))
        or callable(getattr(plugin, "is_available", None))
    ):
        raise ScannerContractError(name, "missing is_applicable()/is_available()")
    if not callable(getattr(plugin, "run", None)):
        raise ScannerContractError(name, "missing run()")


def _contract_name(plugin: Any) -> str:
    """Best-effort identity for an already-invalid plug-in, for the error text."""
    name = getattr(plugin, "name", None)
    return name if isinstance(name, str) and name.strip() else type(plugin).__name__


def _check_finding(finding: Any, index: int) -> str | None:
    """Return a reason string when *finding* is not a well-formed finding."""
    if not isinstance(finding, dict):
        return f"findings[{index}] is {type(finding).__name__}, expected dict"
    rule_id = finding.get("rule_id")
    if not isinstance(rule_id, str) or not rule_id.strip():
        return f"findings[{index}] has no non-empty string 'rule_id'"
    severity = finding.get("severity")
    if not isinstance(severity, str) or severity_rank(severity) < 0:
        return f"findings[{index}] severity {severity!r} is not on the AutoFix scale"
    for field_name in _FINDING_TEXT_FIELDS:
        value = finding.get(field_name)
        if value is not None and not isinstance(value, str):
            return f"findings[{index}].{field_name} must be a string or None"
    for field_name in _FINDING_INT_FIELDS:
        value = finding.get(field_name)
        if value is not None and not isinstance(value, int):
            return f"findings[{index}].{field_name} must be an int or None"
    return None


def validate_scanner_result(result: Any, *, expected_name: str) -> ScannerResult:
    """Validate a plug-in's returned result and return it narrowed.

    Raises :class:`ScannerContractError` -- never an empty finding list -- when the
    value is not a :class:`ScannerResult`, carries a different parser contract,
    claims another scanner's name, uses an unknown status, pairs a non-completed
    status with findings, has malformed findings, or is not strict JSON.
    """
    if not isinstance(result, ScannerResult):
        raise ScannerContractError(
            expected_name, f"run() returned {type(result).__name__}, expected ScannerResult"
        )
    if result.parser_version != PARSER_CONTRACT_VERSION:
        raise ParserContractMismatch(
            expected_name, PARSER_CONTRACT_VERSION, str(result.parser_version)
        )
    if result.scanner_name != expected_name:
        raise ScannerContractError(
            expected_name, f"result.scanner_name {result.scanner_name!r} does not match"
        )
    try:
        ScannerStatus(result.status)
    except ValueError:
        raise ScannerContractError(
            expected_name, f"result.status {result.status!r} is not a scanner status"
        ) from None
    if not isinstance(result.findings, list):
        raise ScannerContractError(
            expected_name, f"result.findings is {type(result.findings).__name__}, expected list"
        )
    if result.status != RAN_STATUS and result.findings:
        raise ScannerContractError(
            expected_name,
            f"status {result.status!r} carries findings; a scanner that did not run cannot report results",
        )
    for index, finding in enumerate(result.findings):
        issue = _check_finding(finding, index)
        if issue is not None:
            raise ScannerContractError(expected_name, issue)
    try:
        json.dumps(
            {"metadata": result.to_metadata(), "findings": result.findings},
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ScannerContractError(expected_name, f"result is not JSON-serialisable: {exc}") from exc
    return result
