"""RepoFixOS operating modes and audit profiles (spec sections 3 and 5.2).

The engine has always executed in three internal modes -- ``report``,
``propose`` and ``autofix``. The proposal specifies four operator-facing modes
with different names and one extra mode (``security``) that has no internal
equivalent. This module is the single translation point between the two
vocabularies so no other module has to know that both exist.

Audit profiles are named scanner/severity bundles (``minimal``, ``standard``,
``production``, ``security``). Applying a profile replaces the configured
scanner selection and the failure threshold; it never touches policy limits.
"""

from __future__ import annotations

from dataclasses import dataclass

from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import ConfigurationError

#: Operator-facing modes from the proposal.
SPEC_MODES: tuple[str, ...] = ("audit", "assist", "safe-auto", "security")

#: Internal execution modes understood by the scan/repair engine.
INTERNAL_MODES: tuple[str, ...] = ("report", "propose", "autofix")

#: Operator-facing mode -> internal mode.
SPEC_TO_INTERNAL: dict[str, str] = {
    "audit": "report",
    "assist": "propose",
    "safe-auto": "autofix",
    "security": "report",
}

#: Internal mode -> operator-facing mode, so stored runs can be reported in one
#: vocabulary. ``security`` is not reachable from an internal mode: it is a
#: profile choice, not a different execution engine.
INTERNAL_TO_SPEC: dict[str, str] = {
    "report": "audit",
    "propose": "assist",
    "autofix": "safe-auto",
}

#: Legacy spellings accepted on the command line so existing scripts keep
#: working. They map onto the operator-facing vocabulary.
_LEGACY_ALIASES: dict[str, str] = {
    "report": "audit",
    "propose": "assist",
    "autofix": "safe-auto",
}


@dataclass(frozen=True)
class AuditProfile:
    """A named bundle of scanners and a failure threshold."""

    name: str
    enabled_scanners: tuple[str, ...]
    optional_scanners: tuple[str, ...]
    failure_severity_threshold: str
    description: str


#: The four profiles named in the proposal. Scanner ids come from the validated
#: support matrix plus the registered experimental adapters; an unavailable
#: scanner is always reported as a coverage gap, never as a clean result.
AUDIT_PROFILES: dict[str, AuditProfile] = {
    "minimal": AuditProfile(
        name="minimal",
        enabled_scanners=("ruff",),
        optional_scanners=("mypy",),
        failure_severity_threshold="critical",
        description="Lint and code-quality only. Fastest gate for a local edit loop.",
    ),
    "standard": AuditProfile(
        name="standard",
        enabled_scanners=("ruff", "mypy"),
        optional_scanners=("bandit", "detect-secrets"),
        failure_severity_threshold="high",
        description="Lint and type checks, with security scanners reported but not blocking.",
    ),
    "production": AuditProfile(
        name="production",
        enabled_scanners=("ruff", "mypy", "bandit", "detect-secrets"),
        optional_scanners=("pip-audit",),
        failure_severity_threshold="medium",
        description="Full validated matrix. Dependency audit needs network and stays optional.",
    ),
    "security": AuditProfile(
        name="security",
        enabled_scanners=("bandit", "detect-secrets"),
        optional_scanners=("pip-audit", "semgrep", "gitleaks", "trivy", "osv-scanner"),
        failure_severity_threshold="medium",
        description="Security-focused scanners only. No repair is attempted in this profile.",
    ),
}

#: Profiles whose scanners are never allowed to reach the network.
OFFLINE_SAFE_PROFILES: frozenset[str] = frozenset({"minimal", "standard", "production", "security"})


def resolve_mode(value: str) -> tuple[str, str]:
    """Translate an operator-facing mode into ``(spec_mode, internal_mode)``.

    Raises :class:`ConfigurationError` for an unknown mode. Legacy spellings
    (``report``/``propose``/``autofix``) are accepted and mapped onto the
    operator-facing vocabulary.
    """
    key = (value or "").strip().lower()
    if not key:
        raise ConfigurationError("A mode is required. Expected one of: " + ", ".join(SPEC_MODES))
    spec_mode = _LEGACY_ALIASES.get(key, key)
    if spec_mode not in SPEC_TO_INTERNAL:
        raise ConfigurationError(
            f"Invalid --mode {value!r}. Expected one of: {', '.join(SPEC_MODES)}."
        )
    return spec_mode, SPEC_TO_INTERNAL[spec_mode]


def mode_allows_repair(spec_mode: str) -> bool:
    """True when the mode may generate a candidate patch."""
    return spec_mode in ("assist", "safe-auto")


def mode_allows_unattended_acceptance(spec_mode: str) -> bool:
    """True only for ``safe-auto``: the only mode that may accept unattended."""
    return spec_mode == "safe-auto"


def default_profile_for_mode(spec_mode: str) -> str | None:
    """Profile applied when the operator did not name one."""
    return "security" if spec_mode == "security" else None


def resolve_profile(value: str) -> AuditProfile:
    """Look up a named profile or raise :class:`ConfigurationError`."""
    key = (value or "").strip().lower()
    profile = AUDIT_PROFILES.get(key)
    if profile is None:
        raise ConfigurationError(
            f"Invalid --profile {value!r}. Expected one of: {', '.join(sorted(AUDIT_PROFILES))}."
        )
    return profile


def apply_profile(config: AutoFixConfig, profile_name: str) -> AutoFixConfig:
    """Return a copy of *config* with the named profile's scanners and threshold.

    Only the scanner selection and the failure threshold change. Budgets,
    approval gates and sandbox settings are left alone: a profile is a
    coverage choice, never a permission.
    """
    profile = resolve_profile(profile_name)
    scanners = config.scanners.model_copy(
        update={
            "enabled": list(profile.enabled_scanners),
            "optional": list(profile.optional_scanners),
        }
    )
    policy = config.policy.model_copy(
        update={"failure_severity_threshold": profile.failure_severity_threshold}
    )
    return config.model_copy(update={"scanners": scanners, "policy": policy})
