"""Evidence orchestration: pinned snapshots, PEP508 ranges, bounded no-write stages."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from autofix_os.github.api import GitHubAPIError
from autofix_os.github.isolated_behavior import IsolatedProbeResult
from autofix_os.github.review_orchestration import (
    match_declared_dependency,
    orchestrate_cross_repo_review,
)


def _repo(root: Path, project: str) -> tuple[Path, str]:
    root.mkdir()
    (root / "pyproject.toml").write_text(project, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True, timeout=10, capture_output=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, timeout=10, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Test",
         "-c", "user.email=test@example.invalid", "commit", "-qm", "baseline"],
        check=True, timeout=10, capture_output=True,
    )
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True, timeout=10, capture_output=True, text=True,
    )
    return root, result.stdout.strip()


@pytest.fixture
def snapshots(tmp_path: Path) -> dict[str, Any]:
    before, old_sha = _repo(
        tmp_path / "before", '[project]\nname="click"\nversion="8.1.0"\n',
    )
    after, new_sha = _repo(
        tmp_path / "after", '[project]\nname="click"\nversion="8.2.0.dev"\n',
    )
    consumer, consumer_sha = _repo(
        tmp_path / "typer",
        '[project]\nname="typer"\nversion="0.1"\ndependencies=["click >= 8.0.0"]\n',
    )
    return {
        "consumer_root": consumer,
        "consumer_sha": consumer_sha,
        "baseline_root": before,
        "baseline_sha": old_sha,
        "changed_root": after,
        "changed_sha": new_sha,
        "provider_package": "click",
        "members": {"make_metavar"},
    }


class Scanner:
    def __init__(self, level: str = "annotated-collection-receiver-candidate") -> None:
        self.called = 0
        self.level = level

    def __call__(
        self, root: Path, *, provider_package: str, members: set[str]
    ) -> Any:
        self.called += 1
        assert provider_package == "click"
        assert root.is_dir()
        assert members == {"make_metavar"}
        return _ScanResult(self.level)


class _ScanResult:
    def __init__(self, level: str):
        self.level = level

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_package": "click",
            "matches": [{
                "consumer_path": "typer/rich_utils.py",
                "line": 373,
                "evidence_level": self.level,
            }],
            "omitted_files": 0,
        }


def test_exact_version_range_allows_prerelease_snapshot(snapshots: dict[str, Any]) -> None:
    result = match_declared_dependency(
        snapshots["changed_root"], snapshots["consumer_root"],
        provider_package="click",
    )
    assert result.status == "declared_range_allows_snapshot"
    assert result.provider_version == "8.2.0.dev"
    assert result.declared_requirement == "click>=8.0.0"
    assert result.caveats and "prerelease" in result.caveats[0]


def test_version_excluded_and_not_claimed_as_compatible(
    snapshots: dict[str, Any],
) -> None:
    consumer = snapshots["consumer_root"]
    (consumer / "pyproject.toml").write_text(
        '[project]\nname="typer"\ndependencies=["click < 8.2.0.dev"]\n',
        encoding="utf-8",
    )
    result = match_declared_dependency(
        snapshots["changed_root"], consumer, provider_package="click"
    )
    assert result.status == "declared_range_excludes_snapshot"


@pytest.mark.parametrize(("declaration", "expected"), [
    ('dependencies=["click>=8; python_version<\"3.12\""]', "conditional_requirement_unresolved"),
    ('dependencies=["httpx>=0.20"]', "not_declared_as_core_dependency"),
    ('dependencies=["click>=8", "click<9"]', "ambiguous_multiple_requirements"),
    ('dependencies=["click @ https://example.com/click.whl"]', "direct_reference_unresolved"),
])
def test_unknown_version_constraints_fail_closed(
    snapshots: dict[str, Any], declaration: str, expected: str
) -> None:
    if "python_version" in declaration:
        declaration = 'dependencies=[\'click>=8; python_version < "3.12"\']'
    elif "click<9" in declaration:
        declaration = 'dependencies=["click>=8", "click<9"]'
    text = '[project]\nname="typer"\n' + declaration + '\n'
    (snapshots["consumer_root"] / "pyproject.toml").write_text(text, encoding="utf-8")
    value = match_declared_dependency(
        snapshots["changed_root"], snapshots["consumer_root"],
        provider_package="click",
    )
    assert value.status == expected


def test_invalid_or_dynamic_metadata_does_not_get_version_clearance(
    snapshots: dict[str, Any],
) -> None:
    provider = snapshots["changed_root"] / "pyproject.toml"
    provider.write_text('[project]\nname="click"\ndynamic=["version"]\n', encoding="utf-8")
    ev = match_declared_dependency(
        snapshots["changed_root"], snapshots["consumer_root"], provider_package="click"
    )
    assert ev.status == "dynamic_provider_version_unresolved"


def test_no_automatic_execution_or_publishing(
    snapshots: dict[str, Any],
) -> None:
    scanner = Scanner()
    result = orchestrate_cross_repo_review(**snapshots, scanner=scanner).as_dict()
    assert scanner.called == 1
    assert result["version_compatibility"]["status"] == "declared_range_allows_snapshot"
    assert result["independently_observed_behavior"]["status"] == "not_configured"
    assert result["outcome"] == "incomplete_evidence"
    assert result["github_comments_posted"] == 0
    assert result["model_generated_comments_posted"] == 0
    assert result["evidence_ledger"][2]["status"] == "candidate_found"
    assert any("downstream consumer" in a for a in result["next_actions"])
    assert json.loads(json.dumps(result))["schema_version"] == 2


def test_name_only_source_does_not_count_as_strong_caller(
    snapshots: dict[str, Any],
) -> None:
    result = orchestrate_cross_repo_review(
        **snapshots, scanner=Scanner("package-file-method-name-only")
    ).as_dict()
    assert result["evidence_ledger"][2]["status"] == "insufficient_evidence"


def test_probe_execution_is_explicit_only(snapshots: dict[str, Any], tmp_path: Path) -> None:
    probe = tmp_path / "trusted_probe.py"
    probe.write_text("raise SystemExit(0)\n", encoding="utf-8")
    observed: list[bool] = []

    def fake_verifier(**args: Any) -> IsolatedProbeResult:
        observed.append(args["execute"])
        return IsolatedProbeResult(
            "execution_not_authorized" if not args["execute"] else "trusted_probe_regression_observed",
            0 if args["execute"] else None,
            20 if args["execute"] else None,
            None, "a" * 64, 0.0,
        )

    kwargs = {
        **snapshots, "scanner": Scanner(), "behavior_verifier": fake_verifier,
        "probe": probe, "probe_sha256": "a" * 64, "image": "python:3.13-slim",
    }
    preview = orchestrate_cross_repo_review(**kwargs).as_dict()
    assert observed == [False]
    assert preview["outcome"] == "incomplete_evidence"
    live = orchestrate_cross_repo_review(**kwargs, execute_behavior=True).as_dict()
    assert observed == [False, True]
    assert live["outcome"] == "provider_regression_observed_downstream_unverified"
    assert live["model_generated_comments_posted"] == 0


def test_execution_requires_reviewed_probe_and_digest(snapshots: dict[str, Any]) -> None:
    scanner = Scanner()
    with pytest.raises(ValueError, match="explicit probe"):
        orchestrate_cross_repo_review(**snapshots, scanner=scanner, execute_behavior=True)
    assert scanner.called == 0


def test_dirty_snapshot_refused_before_any_analysis(snapshots: dict[str, Any]) -> None:
    (snapshots["consumer_root"] / "untracked_file.py").write_text("x=1\n", encoding="utf-8")
    scanner = Scanner()
    with pytest.raises(GitHubAPIError, match="uncommitted/untracked"):
        orchestrate_cross_repo_review(**snapshots, scanner=scanner)
    assert scanner.called == 0


def test_sha_mismatch_refused_before_analysis(snapshots: dict[str, Any]) -> None:
    scanner = Scanner()
    snapshots["changed_sha"] = "f" * 40
    with pytest.raises(GitHubAPIError, match="HEAD"):
        orchestrate_cross_repo_review(**snapshots, scanner=scanner)
    assert scanner.called == 0
