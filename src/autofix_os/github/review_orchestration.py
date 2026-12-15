"""Read-only, staged cross-repository code review evidence orchestration.

This is a bounded evidence ledger, NOT an autonomous code executor. Every
repository checkout is clean and pinned to an exact caller-supplied SHA.
A declared version range, plausible caller, and a trusted behavioral probe
are separate evidence: none alone establishes a downstream application bug.
"""
from __future__ import annotations

import importlib
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from autofix_os.github.cross_file_review import _trusted_checkout
from autofix_os.github.isolated_behavior import (
    IsolatedProbeResult,
    verify_isolated_behavior,
)


@dataclass(frozen=True)
class VersionEvidence:
    status: str
    package: str
    provider_version: str | None
    declared_requirement: str | None
    provider_metadata: str = "pyproject.toml"
    consumer_metadata: str = "pyproject.toml"
    caveats: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _project_metadata(root: Path) -> dict[str, Any] | None:
    path = root / "pyproject.toml"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 128_000:
            return None
        parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, tomllib.TOMLDecodeError):
        return None
    project = parsed.get("project")
    return project if isinstance(project, dict) else None


def match_declared_dependency(
    provider_root: Path,
    consumer_root: Path,
    *,
    provider_package: str,
) -> VersionEvidence:
    """Compare only core PEP 621 requirements with version *metadata*.

    Uses packaging's PEP 440/508 parser. Never guesses a version from a Git
    branch or overrides a conditional dependency marker with local settings.
    """
    if not provider_package or not all(p.isidentifier() for p in provider_package.split(".")):
        raise ValueError("provider package must be a valid dotted module name")
    provider = _project_metadata(provider_root)
    consumer = _project_metadata(consumer_root)
    if provider is None or consumer is None:
        return VersionEvidence("unsupported_or_missing_metadata", provider_package, None, None)
    declared_version = provider.get("version")
    if not isinstance(declared_version, str) or not declared_version:
        return VersionEvidence("dynamic_provider_version_unresolved", provider_package, None, None)
    try:
        from packaging.requirements import InvalidRequirement, Requirement
        from packaging.utils import canonicalize_name
        from packaging.version import InvalidVersion, Version
    except ImportError:
        return VersionEvidence("pep508_parser_unavailable", provider_package, declared_version, None)
    try:
        version = Version(declared_version)
    except InvalidVersion:
        return VersionEvidence("invalid_provider_version", provider_package, declared_version, None)

    requested = canonicalize_name(provider_package)
    project_name = provider.get("name")
    if not isinstance(project_name, str) or canonicalize_name(project_name) != requested:
        return VersionEvidence(
            "provider_identity_mismatch", provider_package, declared_version, None
        )
    raw = consumer.get("dependencies")
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return VersionEvidence(
            "consumer_core_dependencies_unknown", provider_package, declared_version, None
        )
    matches: list[Any] = []
    for item in raw:
        try:
            requirement = Requirement(item)
        except InvalidRequirement:
            return VersionEvidence(
                "invalid_consumer_requirement", provider_package, declared_version, None
            )
        if canonicalize_name(requirement.name) == requested:
            matches.append(requirement)
    if len(matches) == 0:
        return VersionEvidence("not_declared_as_core_dependency", provider_package, declared_version, None)
    if len(matches) != 1:
        return VersionEvidence("ambiguous_multiple_requirements", provider_package, declared_version, None)
    requirement = matches[0]
    rendered = str(requirement)
    if requirement.marker is not None:
        return VersionEvidence(
            "conditional_requirement_unresolved", provider_package, declared_version, rendered,
            caveats=("Environment marker was not evaluated without an explicit target runtime.",),
        )
    if requirement.url is not None:
        return VersionEvidence(
            "direct_reference_unresolved", provider_package, declared_version, rendered
        )
    try:
        allowed = requirement.specifier.contains(version, prereleases=True)
    except (ValueError, InvalidVersion):
        return VersionEvidence(
            "specifier_evaluation_failed", provider_package, declared_version, rendered
        )
    caveats = (
        "The provider version is a development/prerelease snapshot, not a published-release assertion.",
    ) if version.is_prerelease or version.is_devrelease else ()
    return VersionEvidence(
        "declared_range_allows_snapshot" if allowed else "declared_range_excludes_snapshot",
        provider_package, declared_version, rendered, caveats=caveats,
    )


@dataclass
class OrchestrationReport:
    consumer_sha: str
    provider_base_sha: str
    provider_head_sha: str
    dependency: VersionEvidence
    external_call_evidence: dict[str, Any]
    behavioral_result: dict[str, object]
    evidence_ledger: list[dict[str, str]] = field(default_factory=list)
    next_actions: list[str] = field(default_factory=list)
    outcome: str = "incomplete_evidence"
    github_comments_posted: int = 0
    model_generated_comments_posted: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 2,
            "consumer_commit": self.consumer_sha,
            "provider_base_commit": self.provider_base_sha,
            "provider_changed_commit": self.provider_head_sha,
            "version_compatibility": self.dependency.as_dict(),
            "external_call_evidence": self.external_call_evidence,
            "independently_observed_behavior": self.behavioral_result,
            "evidence_ledger": self.evidence_ledger,
            "next_actions": self.next_actions,
            "outcome": self.outcome,
            "github_comments_posted": self.github_comments_posted,
            "model_generated_comments_posted": self.model_generated_comments_posted,
            "interpretation": (
                "Range acceptance is not runtime compatibility; call sites are "
                "candidates. A probe-only regression cannot prove the downstream "
                "consumer application failed. Nothing is auto-posted or merged."
            ),
        }


def orchestrate_cross_repo_review(
    *,
    consumer_root: Path,
    consumer_sha: str,
    baseline_root: Path,
    baseline_sha: str,
    changed_root: Path,
    changed_sha: str,
    provider_package: str,
    members: set[str],
    probe: Path | None = None,
    probe_sha256: str | None = None,
    image: str | None = None,
    execute_behavior: bool = False,
    scanner: Callable[..., Any] | None = None,
    behavior_verifier: Callable[..., IsolatedProbeResult] = verify_isolated_behavior,
) -> OrchestrationReport:
    """Plan, gather, and independently verify facts with explicit stop gates.

    Repository code is only inspected as data. Docker is never invoked unless
    the caller explicitly requests execution and provides a trusted probe.
    """
    if not members or not all(member.isidentifier() for member in members):
        raise ValueError("changed exported members must be nonempty Python identifiers")
    if execute_behavior and (probe is None or probe_sha256 is None or image is None):
        raise ValueError("execution requires an explicit probe, digest, and image")
    consumer = _trusted_checkout(consumer_root, consumer_sha)
    base = _trusted_checkout(baseline_root, baseline_sha)
    head = _trusted_checkout(changed_root, changed_sha)
    if baseline_sha.lower() == changed_sha.lower():
        raise ValueError("before and after commits must be different")

    dependency = match_declared_dependency(
        head, consumer, provider_package=provider_package
    )
    if scanner is None:
        try:
            kaldrax_module = importlib.import_module("kaldrax.cross_repository")
        except ImportError as exc:
            raise RuntimeError(
                "KALDRAX cross-repository analyzer unavailable; no fabricated evidence"
            ) from exc
        discovered = getattr(kaldrax_module, "discover_external_calls", None)
        if not callable(discovered):
            raise RuntimeError("KALDRAX analyzer does not offer a callable scanner")
        scanner = discovered
    scan = scanner(
        consumer, provider_package=provider_package, members=members,
    )
    observed = scan.to_dict()
    if not isinstance(observed, dict) or not isinstance(observed.get("matches"), list):
        raise ValueError("cross-repository analyzer returned invalid evidence")

    if probe is None:
        behavior: dict[str, object] = {"status": "not_configured", "comments_posted": 0}
    else:
        if not probe_sha256 or not image:
            raise ValueError("probe requires a digest and local image")
        outcome = behavior_verifier(
            baseline_root=base, baseline_sha=baseline_sha,
            changed_root=head, changed_sha=changed_sha,
            probe=probe, probe_sha256=probe_sha256,
            image=image, execute=execute_behavior,
        )
        behavior = outcome.as_dict()

    calls = observed["matches"]
    strong = sum(
        isinstance(call, dict) and call.get("evidence_level") in {
            "import-linked-module-expression",
            "import-linked-class-expression",
            "annotated-collection-receiver-candidate",
        }
        for call in calls
    )
    statuses = [
        {"stage": "snapshot_pinning", "status": "verified", "meaning": "Three exact, clean Git SHAs"},
        {
            "stage": "dependency_version_range",
            "status": dependency.status,
            "meaning": "Manifest permission only, never a successful compatibility test",
        },
        {
            "stage": "downstream_symbol_discovery",
            "status": "candidate_found" if strong else "insufficient_evidence",
            "meaning": f"{strong} import/annotation-linked candidate(s) out of {len(calls)} matches",
        },
        {
            "stage": "independent_behavior",
            "status": str(behavior.get("status", "unknown")),
            "meaning": "Trusted probe on two isolated snapshots; consumer never executed",
        },
        {
            "stage": "publishing",
            "status": "disabled",
            "meaning": "No model-generated comments, checks, commits, or merges",
        },
    ]
    todo = []
    if dependency.status not in {
        "declared_range_allows_snapshot", "declared_range_excludes_snapshot"
    }:
        todo.append("Resolve target package version/metadata and dependency range without guessing.")
    if strong == 0:
        todo.append("Gather stronger downstream symbol/receiver evidence; do not assert a consumer bug.")
    if behavior.get("status") != "trusted_probe_regression_observed":
        todo.append("Run an approved isolated before/after probe only with explicit authorization.")
    todo.append("Independently reproduce the downstream consumer failure before claiming an application bug.")
    return OrchestrationReport(
        consumer_sha, baseline_sha, changed_sha,
        dependency, observed, behavior,
        evidence_ledger=statuses, next_actions=todo,
        outcome=(
            "provider_regression_observed_downstream_unverified"
            if behavior.get("status") == "trusted_probe_regression_observed"
            else "incomplete_evidence"
        ),
    )
