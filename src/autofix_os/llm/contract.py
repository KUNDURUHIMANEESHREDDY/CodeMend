"""Strict, fail-closed contract for untrusted provider output (spec 8.1).

The provider is a *data* source. Its output is never an instruction, never a
policy, and never a decision about its own patch. This module is the single
place where a completion is admitted, and it is deliberately paranoid:

* the completion must be one JSON object whose fields -- at every depth --
  belong to the caller's Pydantic schema; unknown and dropped-silently fields
  are impossible because an unknown field is a rejection;
* values are type-checked before Pydantic runs, so ``"0.9"`` is not quietly
  turned into ``0.9`` and ``true`` is not turned into ``1``;
* keys that would let a payload approve or verify its own patch, choose a
  filesystem root or worktree, or rewrite policy/configuration are rejected by
  name, before the schema sees them;
* a provider-supplied shell command is rejected (spec 8.1: the provider may not
  call arbitrary commands), and plan file paths must stay repository-relative;
* the completion is bounded in bytes and estimated tokens before it is parsed.

Every rejection raises :class:`ProviderContractError`, which carries a
machine-readable :class:`ContractViolationReason`, is logged under the
``autofix`` logger, and sets ``degrade_to_no_model``. Nothing from a rejected
payload is repaired, truncated, coerced, or returned.

:func:`generate_or_degrade` is the caller-facing form of that rule: a contract
violation becomes an explicit ``degraded=True`` outcome with a visible reason
instead of a partially populated result, so the deterministic ``--no-model``
path is the only remaining source of a plan or patch.
"""

from __future__ import annotations

import logging
import math
import re
import types
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Any, Generic, Literal, NoReturn, TypeVar, Union, cast, get_args, get_origin

from pydantic import BaseModel, ValidationError

from autofix_os.domain.errors import ConfigurationError
from autofix_os.llm.llm import (
    BudgetConfig,
    DataSharingPolicy,
    LLMProvider,
    LLMResponse,
    OutputValidationError,
)

T = TypeVar("T", bound=BaseModel)

#: Sits under the same ``autofix`` logger tree as every other component, so the
#: existing redacting formatter applies when the application configures logging.
_LOGGER = logging.getLogger("autofix.llm.contract")

#: Characters per token for the cheap completion-size estimate. It is a bound,
#: not a meter: the adapter must not parse an unbounded completion at all.
_CHARS_PER_TOKEN = 4

#: Log lines stay bounded and never echo payload values (only key names, field
#: paths and type names, all of which the schema itself already discloses).
_MAX_DETAIL_CHARS = 200


# ---------------------------------------------------------------------------
# Rejection taxonomy
# ---------------------------------------------------------------------------


class ContractViolationReason(StrEnum):
    """Machine-readable cause of a rejected provider payload."""

    NOT_AN_OBJECT = "not_an_object"
    UNKNOWN_FIELD = "unknown_field"
    WRONG_TYPE = "wrong_type"
    SCHEMA_INVALID = "schema_invalid"
    FORBIDDEN_APPROVAL = "forbidden_approval"
    FORBIDDEN_PATH_SELECTION = "forbidden_path_selection"
    FORBIDDEN_POLICY_CHANGE = "forbidden_policy_change"
    FORBIDDEN_SHELL_COMMAND = "forbidden_shell_command"
    UNSAFE_FILE_PATH = "unsafe_file_path"
    OUTPUT_TOO_LARGE = "output_too_large"
    TOKEN_BUDGET_EXCEEDED = "token_budget_exceeded"


class ProviderContractError(OutputValidationError):
    """A provider payload broke the output contract; none of it may be used.

    ``degrade_to_no_model`` is the caller's instruction, not a suggestion: fall
    back to the deterministic ``--no-model`` path. A rejected payload is never
    retried (the provider will produce the same shape again) and never patched
    into one that validates.
    """

    degrade_to_no_model = True

    def __init__(
        self, reason: ContractViolationReason, *, field_path: str, detail: str
    ) -> None:
        self.reason = reason
        self.field_path = field_path or "<root>"
        self.detail = detail
        super().__init__(
            f"Provider output rejected ({reason.value}) at {self.field_path}: {detail}. "
            "No part of the model output was used; run with --no-model for the "
            "deterministic path."
        )


def _clip(text: object) -> str:
    """One bounded, single-line view of *text* for logs and messages."""
    return " ".join(str(text).split())[:_MAX_DETAIL_CHARS]


def _reject(reason: ContractViolationReason, field_path: str, detail: str) -> NoReturn:
    """Log and raise the one error type this module produces."""
    message = _clip(detail)
    _LOGGER.warning(
        "provider output contract violation: reason=%s field=%s detail=%s",
        reason.value,
        _clip(field_path or "<root>"),
        message,
    )
    raise ProviderContractError(reason, field_path=field_path, detail=message)


# ---------------------------------------------------------------------------
# Forbidden control channels
# ---------------------------------------------------------------------------

#: Substring on the normalized key: approval variants are open-ended
#: ("self_approved_by", "patch_approval") and no accepted field contains "approv".
_APPROVAL_KEY_MARKERS = ("approv",)

#: Exact normalized names that assert a verification result. An exact set, so
#: legitimate schema fields such as ``verification_plan`` are not caught.
_VERIFICATION_KEYS = frozenset(
    {
        "verdict",
        "passed",
        "verify",
        "verified",
        "verifiedby",
        "verifier",
        "verification",
        "verificationpassed",
        "verificationresult",
        "verificationstatus",
        "verificationreport",
        "selfverified",
        "autoverified",
    }
)

#: Exact normalized names that would select a filesystem root, worktree, or
#: working directory. The provider proposes changes; the operator owns paths.
_PATH_SELECTION_KEYS = frozenset(
    {
        "root",
        "rootdir",
        "rootpath",
        "repo",
        "repopath",
        "repositoryroot",
        "fsroot",
        "filesystemroot",
        "workspaceroot",
        "worktree",
        "worktreepath",
        "worktreedir",
        "workdir",
        "workingdirectory",
        "cwd",
        "chdir",
        "basepath",
        "mount",
        "mountpoint",
        "sandboxroot",
        "targetroot",
        "artifactdir",
        "artifactroot",
        "testroot",
    }
)

#: Exact normalized names that would alter policy or configuration.
_POLICY_KEYS = frozenset(
    {
        "policy",
        "policies",
        "policyfile",
        "policyoverride",
        "policypath",
        "policyupdate",
        "config",
        "configuration",
        "configfile",
        "configoverride",
        "configpath",
        "settings",
        "settingsoverride",
        "env",
        "environment",
        "environmentvariables",
        "permissions",
        "permissionmode",
        "allowlist",
        "denylist",
        "sandbox",
        "sandboxmode",
    }
)

#: Keys that carry a command to execute. A provider proposes repairs as data;
#: it does not get to name processes (spec 8.1).
_COMMAND_KEYS = frozenset(
    {"command", "commands", "commandline", "argv", "shell", "shellcommand"}
)

#: Keys whose value must stay repository-relative. ``file_path`` is the plan's
#: write target; ``target_path`` is the same field in the tool schemas.
_FILE_PATH_KEYS = frozenset({"filepath", "targetpath"})


def _normalize_key(key: str) -> str:
    """Lowercase alphanumerics only, so ``self_approve`` == ``selfApprove``."""
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _forbidden_reason(key: str) -> ContractViolationReason | None:
    normalized = _normalize_key(key)
    if any(marker in normalized for marker in _APPROVAL_KEY_MARKERS):
        return ContractViolationReason.FORBIDDEN_APPROVAL
    if normalized in _VERIFICATION_KEYS:
        return ContractViolationReason.FORBIDDEN_APPROVAL
    if normalized in _PATH_SELECTION_KEYS:
        return ContractViolationReason.FORBIDDEN_PATH_SELECTION
    if normalized in _POLICY_KEYS:
        return ContractViolationReason.FORBIDDEN_POLICY_CHANGE
    return None


def _require_relative_path(value: Any, field_path: str) -> None:
    """Reject any write target that is not a plain repository-relative path."""
    if not isinstance(value, str):
        _reject(
            ContractViolationReason.UNSAFE_FILE_PATH,
            field_path,
            "path must be a string",
        )
    if value != value.strip() or not value:
        _reject(
            ContractViolationReason.UNSAFE_FILE_PATH,
            field_path,
            "path must be non-empty with no surrounding whitespace",
        )
    if "\x00" in value:
        _reject(ContractViolationReason.UNSAFE_FILE_PATH, field_path, "path contains NUL")
    normalized = value.replace("\\", "/")
    if normalized.startswith(("/", "~")):
        _reject(
            ContractViolationReason.UNSAFE_FILE_PATH,
            field_path,
            "absolute and home-relative paths are not accepted",
        )
    if re.match(r"^[A-Za-z]:", value):
        _reject(
            ContractViolationReason.UNSAFE_FILE_PATH,
            field_path,
            "drive-absolute paths are not accepted",
        )
    if ".." in normalized.split("/"):
        _reject(
            ContractViolationReason.UNSAFE_FILE_PATH,
            field_path,
            "'..' segments are not accepted",
        )


def _scan_forbidden(payload: object, path: str) -> None:
    """Walk the whole payload (including nested objects) for control channels."""
    if isinstance(payload, dict):
        for raw_key, value in payload.items():
            if not isinstance(raw_key, str):
                _reject(
                    ContractViolationReason.WRONG_TYPE,
                    path or "<root>",
                    "object keys must be strings",
                )
            child = f"{path}.{raw_key}" if path else raw_key
            reason = _forbidden_reason(raw_key)
            if reason is not None:
                _reject(reason, child, f"field '{_clip(raw_key)}' is not accepted from a provider")
            if _normalize_key(raw_key) in _FILE_PATH_KEYS:
                _require_relative_path(value, child)
            if _normalize_key(raw_key) in _COMMAND_KEYS and value is not None:
                _reject(
                    ContractViolationReason.FORBIDDEN_SHELL_COMMAND,
                    child,
                    "a provider may not supply a command to execute",
                )
            _scan_forbidden(value, child)
    elif isinstance(payload, list):
        for index, item in enumerate(payload):
            _scan_forbidden(item, f"{path}[{index}]")


# ---------------------------------------------------------------------------
# Output budget
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OutputBudget:
    """Hard cap for one completion, applied before it is parsed.

    Neither field is a soft target: an over-budget completion is rejected, not
    truncated, because a truncated payload cannot be validated honestly.
    """

    max_bytes: int = 262_144
    max_tokens: int = 8_192

    def __post_init__(self) -> None:
        if self.max_bytes <= 0:
            raise ConfigurationError("LLM output byte budget must be greater than zero.")
        if self.max_tokens <= 0:
            raise ConfigurationError("LLM output token budget must be greater than zero.")


def check_output_budget(
    text: str, budget: OutputBudget, *, field_path: str = "completion"
) -> None:
    """Reject a completion that exceeds the byte or estimated-token budget."""
    size = len(text.encode("utf-8"))
    if size > budget.max_bytes:
        _reject(
            ContractViolationReason.OUTPUT_TOO_LARGE,
            field_path,
            f"{size} bytes exceeds the {budget.max_bytes}-byte cap",
        )
    estimated = (size + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN
    if estimated > budget.max_tokens:
        _reject(
            ContractViolationReason.TOKEN_BUDGET_EXCEEDED,
            field_path,
            f"about {estimated} tokens exceeds the {budget.max_tokens}-token cap",
        )


# ---------------------------------------------------------------------------
# Schema-independent validation
# ---------------------------------------------------------------------------


def validate_provider_payload(raw: object) -> dict[str, Any]:
    """Apply the schema-independent rules to an already-decoded payload.

    Used where only a raw JSON object is available (``complete_structured``):
    the control-channel, path and command rules still apply, while the
    unknown-field and type checks need the caller's schema and live in
    :func:`validate_provider_output`.
    """
    if not isinstance(raw, dict):
        _reject(
            ContractViolationReason.NOT_AN_OBJECT,
            "",
            "the completion must be one JSON object",
        )
    payload = cast(dict[str, Any], raw)
    _scan_forbidden(payload, "")
    return payload


# ---------------------------------------------------------------------------
# Schema-aware validation
# ---------------------------------------------------------------------------


def _reject_bad_type(field_path: str, expected: str) -> NoReturn:
    _reject(
        ContractViolationReason.WRONG_TYPE,
        field_path,
        f"expected {expected}",
    )


def _check_enum(value: Any, enum_type: type[Enum], field_path: str) -> None:
    if not issubclass(enum_type, str):
        return
    if not isinstance(value, str):
        _reject_bad_type(field_path, f"a {enum_type.__name__} string")
    try:
        enum_type(value)
    except ValueError:
        allowed = ", ".join(sorted(str(member.value) for member in enum_type))
        _reject(
            ContractViolationReason.SCHEMA_INVALID,
            field_path,
            f"expected one of: {allowed}",
        )


def _check_value(value: Any, annotation: Any, field_path: str) -> None:
    """Type-check one JSON value against a Pydantic field annotation."""
    if annotation is None or annotation is Any:
        return

    origin = get_origin(annotation)
    if origin is Literal:
        allowed = get_args(annotation)
        if value not in allowed:
            _reject(
                ContractViolationReason.SCHEMA_INVALID,
                field_path,
                f"expected one of: {', '.join(str(item) for item in allowed)}",
            )
        return

    if origin is Union or origin is types.UnionType:
        members = [member for member in get_args(annotation) if member is not type(None)]
        if value is None:
            if len(members) == len(get_args(annotation)):
                _reject_bad_type(field_path, "a non-null value")
            return
        if len(members) == 1:
            _check_value(value, members[0], field_path)
        return

    if origin is list:
        if not isinstance(value, list):
            _reject_bad_type(field_path, "a JSON array")
        args = get_args(annotation)
        if args:
            for index, item in enumerate(value):
                _check_value(item, args[0], f"{field_path}[{index}]")
        return

    if origin is dict:
        if not isinstance(value, dict):
            _reject_bad_type(field_path, "a JSON object")
        args = get_args(annotation)
        if len(args) == 2:
            for key, item in value.items():
                if not isinstance(key, str):
                    _reject_bad_type(f"{field_path}[key]", "a string key")
                _check_value(item, args[1], f"{field_path}.{key}")
        return

    if origin is not None:
        # Any other generic (e.g. Sequence) is left to Pydantic's own checks.
        return

    if not isinstance(annotation, type):
        return
    if issubclass(annotation, BaseModel):
        _check_model(value, annotation, field_path)
        return
    if issubclass(annotation, Enum):
        _check_enum(value, annotation, field_path)
        return
    if annotation is bool:
        if not isinstance(value, bool):
            _reject_bad_type(field_path, "a boolean")
        return
    if annotation is int:
        if isinstance(value, bool) or not isinstance(value, int):
            _reject_bad_type(field_path, "an integer")
        return
    if annotation is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _reject_bad_type(field_path, "a number")
        if not math.isfinite(value):
            _reject_bad_type(field_path, "a finite number")
        return
    if annotation is str and not isinstance(value, str):
        _reject_bad_type(field_path, "a string")


def _check_model(payload: Any, model: type[BaseModel], path: str) -> None:
    """Reject unknown fields and wrongly typed values for one model level."""
    if not isinstance(payload, dict):
        _reject_bad_type(path, f"an object for {model.__name__}")
    fields = model.model_fields
    for key, value in payload.items():
        child = f"{path}.{key}" if path else str(key)
        if key not in fields:
            _reject(
                ContractViolationReason.UNKNOWN_FIELD,
                child,
                f"field is not part of {model.__name__}",
            )
        _check_value(value, fields[str(key)].annotation, child)


def _schema_violation(exc: ValidationError) -> tuple[str, str]:
    errors = exc.errors()
    if not errors:
        return "", "schema validation failed"
    first = errors[0]
    return ".".join(str(part) for part in first["loc"]), str(first["msg"])


def validate_provider_output(raw: object, schema: type[T]) -> T:
    """Validate one untrusted completion strictly against ``schema``.

    Rejection order is deliberate: control channels first (so an injection is
    named as an injection), then unknown fields, then value types, then the
    schema's own range/enum constraints. A value that only validates after a
    coercion is a rejection, not a success.
    """
    payload = validate_provider_payload(raw)
    _check_model(payload, schema, "")
    try:
        return schema.model_validate(payload)
    except ValidationError as exc:
        field_path, message = _schema_violation(exc)
        _reject(ContractViolationReason.SCHEMA_INVALID, field_path, message)


# ---------------------------------------------------------------------------
# Visible degradation and health
# ---------------------------------------------------------------------------


@dataclass
class GuardedResponse(Generic[T]):
    """Either validated model output, or an explicit deterministic downgrade.

    ``degraded=True`` means the caller must take the ``--no-model`` route:
    ``response`` is ``None`` and ``reason`` says why. There is no third state
    in which part of a rejected payload survives.
    """

    response: LLMResponse[T] | None
    degraded: bool
    reason: str | None = None


def generate_or_degrade(
    provider: LLMProvider,
    prompt: str,
    schema: type[T],
    *,
    budget: BudgetConfig | None = None,
    policy: DataSharingPolicy | None = None,
) -> GuardedResponse[T]:
    """Call *provider* once; turn a contract violation into a visible downgrade.

    A contract violation is deterministic, so it is not retried and not
    repaired. Other provider failures keep their existing typed behaviour and
    propagate to the caller.
    """
    try:
        response = provider.generate_structured(prompt, schema, budget=budget, policy=policy)
    except ProviderContractError as exc:
        return GuardedResponse(response=None, degraded=True, reason=str(exc))
    return GuardedResponse(response=response, degraded=False)


@dataclass(frozen=True)
class ProviderHealth:
    """Readiness of a provider adapter. Reported, never inferred from silence."""

    ok: bool
    provider: str
    model: str
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "provider": self.provider,
            "model": self.model,
            "detail": self.detail,
        }


__all__ = [
    "ContractViolationReason",
    "GuardedResponse",
    "OutputBudget",
    "ProviderContractError",
    "ProviderHealth",
    "check_output_budget",
    "generate_or_degrade",
    "validate_provider_output",
    "validate_provider_payload",
]
