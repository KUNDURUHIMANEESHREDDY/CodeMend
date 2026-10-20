"""RepoFixOS risk tiers R0-R4 (spec section 11.3).

The engine already refuses unattended repair for high-risk categories, but it
expresses that as an ad-hoc category list plus a single-letter tier allowlist.
The proposal names five explicit tiers with defined default behaviour, so this
module provides the tier vocabulary and the two questions the rest of the
system needs to ask:

* :func:`classify_risk` -- which tier does this change fall into?
* :func:`requires_approval` -- must a human accept it?

The rules here are deliberately conservative: a change is placed in the highest
tier any of its signals supports, never the lowest.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum


class RiskTier(StrEnum):
    """The five tiers named in the proposal."""

    R0_MECHANICAL = "R0"
    R1_LOCALIZED = "R1"
    R2_BEHAVIOR_SENSITIVE = "R2"
    R3_SECURITY_SENSITIVE = "R3"
    R4_DESTRUCTIVE = "R4"


#: Categories that only change presentation, never behaviour.
MECHANICAL_CATEGORIES: frozenset[str] = frozenset({"formatting", "format", "lint"})

#: Categories that are local, well-understood code defects.
LOCALIZED_CATEGORIES: frozenset[str] = frozenset(
    {"code_quality", "type_error", "bug", "test", "style", "unused_code"}
)

#: Categories that change observable behaviour of a public surface.
BEHAVIOR_SENSITIVE_CATEGORIES: frozenset[str] = frozenset(
    {"api", "compatibility", "refactor", "data", "performance", "dependency", "build"}
)

#: Categories that must never be accepted without a human decision.
SECURITY_SENSITIVE_CATEGORIES: frozenset[str] = frozenset(
    {
        "auth",
        "authorization",
        "crypto",
        "secrets",
        "security",
        "ci",
        "deploy",
        "infra",
        "migration",
        "infrastructure",
        "config",
    }
)

#: Path fragments that mark a change as destructive or production-facing.
DESTRUCTIVE_PATH_MARKERS: tuple[str, ...] = (
    "infra/production",
    "infrastructure/production",
    "terraform",
    "k8s/",
    "kubernetes/",
    "helm/",
    "migrations/",
    "alembic/versions",
    ".github/workflows/release",
    "docker-compose",
)

#: Path fragments that make a change security-sensitive.
SECURITY_PATH_MARKERS: tuple[str, ...] = (
    ".github/workflows",
    "auth",
    "crypto",
    "secret",
    "credential",
    "key",
    "permission",
)

#: Tiers a low-risk unattended mode may accept on its own.
AUTO_ACCEPTABLE_TIERS: frozenset[RiskTier] = frozenset(
    {RiskTier.R0_MECHANICAL, RiskTier.R1_LOCALIZED}
)

#: Tiers that are never accepted automatically under any mode.
NEVER_UNATTENDED_TIERS: frozenset[RiskTier] = frozenset(
    {RiskTier.R3_SECURITY_SENSITIVE, RiskTier.R4_DESTRUCTIVE}
)


def _classify_paths(changed_paths: Iterable[str]) -> RiskTier | None:
    """The tier implied by the changed paths, or ``None`` when there is no signal."""
    tier: RiskTier | None = None
    for raw in changed_paths:
        low = str(raw).replace("\\", "/").lower()
        if any(marker in low for marker in DESTRUCTIVE_PATH_MARKERS):
            return RiskTier.R4_DESTRUCTIVE
        if any(marker in low for marker in SECURITY_PATH_MARKERS):
            tier = RiskTier.R3_SECURITY_SENSITIVE
    return tier


def classify_risk(
    category: str,
    severity: str = "",
    changed_paths: Iterable[str] = (),
) -> RiskTier:
    """Return the tier for a change to a finding of *category*.

    The highest tier supported by any signal wins, so a lint fix in a
    deployment workflow is treated as security-sensitive, not mechanical.
    """
    cat = (category or "").strip().lower()
    sev = (severity or "").strip().lower()

    if cat in SECURITY_SENSITIVE_CATEGORIES:
        tier = RiskTier.R3_SECURITY_SENSITIVE
    elif cat in BEHAVIOR_SENSITIVE_CATEGORIES:
        tier = RiskTier.R2_BEHAVIOR_SENSITIVE
    elif cat in LOCALIZED_CATEGORIES:
        tier = RiskTier.R1_LOCALIZED
    elif cat in MECHANICAL_CATEGORIES:
        tier = RiskTier.R0_MECHANICAL
    else:
        tier = RiskTier.R1_LOCALIZED

    # A mechanical change that is really a behavioural edit is not R0.
    if tier is RiskTier.R0_MECHANICAL and sev in ("high", "critical"):
        tier = RiskTier.R1_LOCALIZED

    path_tier = _classify_paths(changed_paths)
    if path_tier is None:
        return tier
    order = list(RiskTier)
    return max(tier, path_tier, key=order.index)


def requires_approval(tier: RiskTier) -> bool:
    """True when a human must accept a change of this tier."""
    return tier not in AUTO_ACCEPTABLE_TIERS


def may_accept_unattended(tier: RiskTier) -> bool:
    """True only for R0/R1, and never for R3/R4."""
    return tier in AUTO_ACCEPTABLE_TIERS and tier not in NEVER_UNATTENDED_TIERS


def tier_description(tier: RiskTier) -> str:
    """One-line human description used by CLI output and reports."""
    return {
        RiskTier.R0_MECHANICAL: "R0 mechanical: formatter/linter correction, no semantic change",
        RiskTier.R1_LOCALIZED: "R1 localized: bounded defect fix with a focused check",
        RiskTier.R2_BEHAVIOR_SENSITIVE: "R2 behaviour-sensitive: public API or data behaviour changes",
        RiskTier.R3_SECURITY_SENSITIVE: "R3 security-sensitive: auth, crypto, secrets, CI or infra",
        RiskTier.R4_DESTRUCTIVE: "R4 destructive/production: migration, deploy or remote data change",
    }[tier]
