"""Configuration schemas for CodeMend.

Every section named in the proposal's example configuration is implemented
here, and unknown keys are rejected rather than ignored. Silently dropping a
key such as ``protected_paths`` would let an operator believe a safety
control is enforced when nothing enforces it, so the models forbid extras.

The proposal's example uses ``[provider]``; this implementation has always
used ``[llm]``. Both are accepted: the loader maps a configured ``[provider]``
section onto the ``[llm]`` fields so the documented example works without two
sources of truth.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from autofix_os.security.path_safety import (
    PathSafetyError,
    normalize_protected_patterns,
)

#: The configuration schema version this build understands.
SUPPORTED_SCHEMA_VERSION = 1


def _default_enabled_scanners() -> list[str]:
    """The declared Phase 2 support matrix, resolved lazily to avoid an import cycle."""
    from autofix_os.scanners.matrix import SUPPORTED_SCANNER_IDS

    return list(SUPPORTED_SCANNER_IDS)


class _StrictModel(BaseModel):
    """Base model that rejects unknown keys instead of dropping them."""

    model_config = ConfigDict(extra="forbid")


class GeneralConfig(_StrictModel):
    """Run-level defaults from the proposal's ``[general]`` section."""

    mode: Literal["audit", "assist", "safe-auto", "security"] = "audit"
    default_profile: Literal["minimal", "standard", "production", "security"] = "production"
    max_attempts: int = 3
    time_budget_seconds: int = 1800
    max_changed_files: int = 8
    max_diff_lines: int = 400
    retain_worktrees: bool = True
    retain_days: int = 14
    telemetry: Literal["off", "on"] = "off"


class GitConfig(_StrictModel):
    """Git safety switches from the proposal's ``[git]`` section."""

    repair_branch_prefix: str = "repofix/"
    allow_push: bool = False
    allow_force_push: bool = False
    allow_protected_branch_write: bool = False
    require_clean_source_worktree: bool = True


class ApprovalConfig(_StrictModel):
    """Approval policy from the proposal's ``[approval]`` section.

    Every protected action defaults to ``required``: it may only be performed
    by an explicit, human-initiated command. ``allow`` removes the gate,
    ``deny`` blocks the action outright. A repository-local policy may only
    make a gate stricter -- never looser.
    """

    accept_repairs: Literal["required", "allow", "deny"] = "required"
    push_branch: Literal["required", "allow", "deny"] = "required"
    create_pull_request: Literal["required", "allow", "deny"] = "required"
    security_sensitive_changes: Literal["required", "allow", "deny"] = "required"
    package_install: Literal["required", "allow", "deny"] = "required"


class ProviderConfig(_StrictModel):
    """The proposal's ``[provider]`` section, mapped onto :class:`LLMConfig`."""

    #: ``none`` (no model) is the default: the deterministic test double is an
    #: explicit opt-in, never something a configuration inherits by accident.
    name: str = "none"
    enabled: bool = False
    send_repository_context: bool = False
    max_context_chars: int = 30000
    request_timeout_seconds: int = 120


class ScannersConfig(_StrictModel):
    #: Scanner ids to run. Defaults to the validated Phase 2 matrix.
    enabled: list[str] = Field(default_factory=_default_enabled_scanners)
    #: Scanners whose failure/timeout/absence is reported but does not make the
    #: run fail (exit 4). Everything else in ``enabled`` is required.
    optional: list[str] = Field(default_factory=list)
    timeout_seconds: int = 300
    tool_paths: dict[str, str] = Field(default_factory=dict)
    max_output_bytes: int = 10_000_000


class ResourceLimitsConfig(_StrictModel):
    wall_clock_timeout_seconds: int = 1800
    memory_limit: str = "2g"
    cpu_limit: str = "2"
    pids_limit: int = 256
    max_files_inspected: int = 10_000
    max_repository_size_mb: int = 500
    max_changed_files_per_repair: int = 10
    max_changed_lines_per_repair: int = 300
    max_attempts_per_finding: int = 3
    total_findings_cap: int = 20


class ModelPriceConfig(_StrictModel):
    """The price of one model, in cents per million tokens.

    The two rates are kept apart because vendors charge prompt and completion
    tokens differently, and the completion is what a repair workflow spends.
    """

    input_cents_per_million: float = 0.0
    output_cents_per_million: float = 0.0


#: A snapshot of public list prices, used when the operator names no price of
#: their own. ``ponytail:`` these are a snapshot, not a live price feed: a
#: stale entry makes the cost cap wrong (too loose or too tight), not merely
#: imprecise. Override any entry in ``config.toml`` (``[llm.prices.<model>]``)
#: and refresh this table when the vendor changes a price.
DEFAULT_MODEL_PRICES: dict[str, ModelPriceConfig] = {
    "gpt-4o": ModelPriceConfig(input_cents_per_million=250.0, output_cents_per_million=1000.0),
    "gpt-4o-mini": ModelPriceConfig(input_cents_per_million=15.0, output_cents_per_million=60.0),
    "gpt-4.1": ModelPriceConfig(input_cents_per_million=200.0, output_cents_per_million=800.0),
    "gpt-4.1-mini": ModelPriceConfig(input_cents_per_million=40.0, output_cents_per_million=160.0),
    # MiniMax publishes one price for the M2 family and one for M3: $0.30 per
    # million input tokens, $1.20 per million output tokens. The prefix
    # matches every point release (m2, m2.1, m2.5, m2.7, m3.x). An operator
    # who buys through a router at a different price overrides the entry.
    "minimax-m2": ModelPriceConfig(input_cents_per_million=30.0, output_cents_per_million=120.0),
    "minimax-m3": ModelPriceConfig(input_cents_per_million=30.0, output_cents_per_million=120.0),
}


class LLMConfig(_StrictModel):
    #: The runtime default is "no model" (``none``). The deterministic test
    #: double (``mock``) stays available, but only when it is asked for.
    provider: str = "none"  # none, mock, openai, anthropic, ollama, custom, opencode
    model: str = "gpt-4o"
    api_key: str | None = None
    endpoint: str | None = None
    request_timeout_seconds: int = 60
    cost_ceiling_cents: float = 500.0  # $5.00 default cap
    token_budget_per_run: int = 100_000
    data_sharing_consent: bool = False
    #: Upper bound on the characters of repository context sent to a provider.
    max_context_chars: int = 30000
    #: Per-model prices, used to turn reported token usage into a cost so the
    #: cost caps can actually be enforced. A model id matches its own entry
    #: exactly, or the longest entry it starts with (``gpt-4o`` covers
    #: ``gpt-4o-2024-08-06``).
    prices: dict[str, ModelPriceConfig] = Field(
        default_factory=lambda: dict(DEFAULT_MODEL_PRICES)
    )
    #: The price applied to a model that has no entry in ``prices``. Zero
    #: means "unpriced": the token caps still apply, the cost cap cannot.
    default_price: ModelPriceConfig = Field(default_factory=ModelPriceConfig)
    #: JSON response mode. ``json_object`` is what almost every
    #: OpenAI-compatible server implements; ``json_schema`` additionally asks
    #: the provider to enforce the Pydantic schema strictly. It is opt-in
    #: because a server that does not support it rejects the request.
    structured_output: Literal["json_object", "json_schema"] = "json_object"


class SandboxConfig(_StrictModel):
    runtime: Literal["docker", "process"] = "docker"
    docker_image: str = "autofix-sandbox:scanner-tools"
    #: The derived sandbox image that carries this repository's own
    #: dependencies.
    #:
    #: When it is set, the judging run uses it instead of
    #: ``docker_image``: the image carries the scanner tools AND the
    #: repository's dependencies, so the suite runs without a
    #: virtualenv, a bind mount or a writable environment area. When it
    #: is empty, the base image is the environment and the prefetched
    #: virtualenv path (if any) is used.
    derived_image: str | None = None
    deny_network: bool = True
    read_only_root: bool = True
    drop_capabilities: list[str] = Field(default_factory=lambda: ["ALL"])
    #: When true, unattended execution requires a real isolation backend.
    required_for_code_execution: bool = True
    #: Network posture of the PREFETCH resolution container -- the one
    #: run that may reach the network. The judging run is always
    #: network-denied: it executes repository code, so it never gets
    #: egress, whatever this says. ``disabled`` refuses the prefetch
    #: outright; ``allowlist`` is refused by name, because the broker
    #: cannot restrict egress to a list and unrestricted egress is not
    #: what an allowlist means.
    network: Literal["disabled", "enabled", "allowlist"] = "enabled"
    allow_host_home_mount: bool = False
    allow_credential_mounts: bool = False
    cpu_limit: int = 2
    memory_limit_mb: int = 4096
    process_limit: int = 128
    command_timeout_seconds: int = 300
    #: Resolve the repository's dependencies on the host into a wheelhouse the
    #: judging container installs from without network. Off by default:
    #: nothing is downloaded unless the operator asked for it.
    prefetch_dependencies: bool = False
    #: The wheelhouse directory, relative to the artifacts directory.
    prefetch_wheelhouse: str = "wheelhouse"
    #: Resolve the dependencies on the HOST instead of in a disposable
    #: container. Off by default: the host never fetches a dependency.
    #: When it is on, the prefetch result, its manifest and the CLI
    #: output name it.
    prefetch_on_host: bool = False
    #: The package index the resolution container may reach. Empty
    #: means the index the image is configured with; a private index
    #: is named here. The container gets this URL and nothing else
    #: from the environment.
    prefetch_index_url: str = ""
    #: The writable area the prefetched environment needs, in megabytes. The
    #: container's own scratch space is far too small for a real environment.
    prefetch_venv_mb: int = 256
    #: The platform the wheels are resolved for: the sandbox image is manylinux,
    #: not the host's platform, and a host wheel will not install there.
    prefetch_platform: str = "manylinux_2_17_x86_64"
    #: The python version of the sandbox image the wheels are resolved for.
    prefetch_python_version: str = "3.11"
    #: The implementation and ABI of the target interpreter.
    prefetch_implementation: str = "cp"
    prefetch_abi: str = "cp311"

    @model_validator(mode="before")
    @classmethod
    def _sync_network_switches(cls, data: Any) -> Any:
        """Keep ``network`` and the legacy ``deny_network`` switch consistent."""
        if not isinstance(data, dict):
            return data
        values = dict(data)
        if "network" in values:
            values["deny_network"] = values["network"] == "disabled"
        elif "deny_network" in values:
            values["network"] = "disabled" if values["deny_network"] else "enabled"
        return values


class PolicyConfig(_StrictModel):
    mode: Literal["report", "propose", "autofix"] = "report"
    allowed_repair_categories: list[str] = Field(
        default_factory=lambda: ["code_quality", "lint", "formatting", "type_error"]
    )
    risk_tier_allowlist: list[str] = Field(default_factory=lambda: ["A"])  # Tier A by default
    require_regression_test: bool = True
    forbid_protected_path_edits: bool = True
    failure_severity_threshold: Literal["critical", "high", "medium", "low", "info", "none"] = "high"
    #: Paths a repair may never touch.
    blocked_paths: list[str] = Field(
        default_factory=lambda: [".git/**", ".ssh/**", "**/.env", "**/*.pem", "**/*.key"]
    )
    #: Paths a repair may only change with a separate, explicit approval.
    protected_paths: list[str] = Field(
        default_factory=lambda: ["repofix.toml", ".github/workflows/**", "infra/production/**"]
    )
    allow_binary_changes: bool = False
    #: Extensions (``".png"``, not ``"png"``) a binary change may touch when
    #: ``allow_binary_changes`` is true. Empty by default: enabling binary
    #: changes without naming an extension still rejects every binary, because
    #: "any binary" is what the policy used to allow implicitly by not looking.
    allowed_binary_extensions: list[str] = Field(default_factory=list)
    allow_dependency_changes: bool = False
    allow_test_deletions: bool = False
    allow_security_policy_changes: bool = False

    @field_validator("protected_paths")
    @classmethod
    def _normalize_protected_paths(cls, value: list[str]) -> list[str]:
        """Reject absolute/traversing entries; keep POSIX-ish repository globs."""
        try:
            return normalize_protected_patterns(value)
        except PathSafetyError as err:
            raise ValueError(str(err)) from err

    @field_validator("allowed_binary_extensions")
    @classmethod
    def _normalize_binary_extensions(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        for item in value:
            if not isinstance(item, str) or not re.fullmatch(r"\.[A-Za-z0-9]+", item.strip()):
                raise ValueError(
                    f"allowed_binary_extensions entries must be one extension like '.png': {item!r}"
                )
            extension = item.strip().lower()
            if extension not in normalized:
                normalized.append(extension)
        return normalized


class GitHubConfig(_StrictModel):
    enabled: bool = True
    use_gh_cli: bool = True
    token: str | None = None
    default_draft_pr: bool = True
    allowed_repositories: list[str] = Field(default_factory=list)


class LoggingConfig(_StrictModel):
    level: str = "INFO"
    json_format: bool = False
    no_color: bool = False
    verbose: bool = False
    debug: bool = False


class StorageConfig(_StrictModel):
    db_path: Path | None = None
    artifacts_dir: Path | None = None
    worktrees_dir: Path | None = None
    artifact_retention_days: int = 30
    audit_retention_days: int = 90
    #: Whether a retention sweep may delete an expired artifact at all. Set
    #: this to ``false`` to keep every artifact and only report what would
    #: have gone; the report is produced either way.
    artifact_retention_enabled: bool = True


#: Finding severities understood by the advisory reviewer, lowest to highest.
REVIEW_SEVERITIES: tuple[str, ...] = ("low", "medium", "high", "critical")
#: ``block_on`` accepts a severity floor or ``never`` (the default: advisory only).
REVIEW_BLOCK_VALUES: tuple[str, ...] = ("never", *REVIEW_SEVERITIES)


class ReviewConfig(_StrictModel):
    """Advisory pull-request / local review settings (``[review]``)."""

    enabled: bool = True
    max_comments: int = Field(default=12, ge=1, le=1000)
    #: Findings below this severity are omitted from reports and review output.
    severity_floor: Literal["low", "medium", "high", "critical"] = "low"
    #: When set, a finding at or above this severity makes the check run fail.
    block_on: Literal["never", "low", "medium", "high", "critical"] = "never"
    #: Include the per-file walkthrough in the review body.
    walkthrough: bool = True
    #: Operator-only: publish without an explicit ``--publish`` flag. A
    #: repository policy can never enable this (see ``REPO_POLICY_ALLOWED_KEYS``).
    auto_submit: bool = False


class AutoFixConfig(_StrictModel):
    #: Persisted schema version. A configuration declaring a different version
    #: is rejected instead of being interpreted under the wrong rules.
    schema_version: int = SUPPORTED_SCHEMA_VERSION
    general: GeneralConfig = Field(default_factory=GeneralConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    approval: ApprovalConfig = Field(default_factory=ApprovalConfig)
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    scanners: ScannersConfig = Field(default_factory=ScannersConfig)
    resources: ResourceLimitsConfig = Field(default_factory=ResourceLimitsConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    policy: PolicyConfig = Field(default_factory=PolicyConfig)
    github: GitHubConfig = Field(default_factory=GitHubConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    review: ReviewConfig = Field(default_factory=ReviewConfig)

    @model_validator(mode="after")
    def _check_schema_version(self) -> AutoFixConfig:
        if self.schema_version != SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported configuration schema_version {self.schema_version}. "
                f"This build supports schema_version {SUPPORTED_SCHEMA_VERSION}."
            )
        return self
