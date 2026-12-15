"""Contract tests for the tag-driven release workflow."""

from __future__ import annotations

from pathlib import Path

WORKFLOW = Path(".github/workflows/release.yml").read_text(encoding="utf-8")


def test_release_builds_on_version_tags_and_never_on_prs() -> None:
    assert 'tags:\n      - "v*"' in WORKFLOW
    assert "pull_request" not in WORKFLOW
    assert "workflow_dispatch:" in WORKFLOW


def test_release_publishes_via_trusted_publishing_with_protected_environment() -> None:
    assert "id-token: write" in WORKFLOW
    assert "name: pypi" in WORKFLOW
    assert "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086" in WORKFLOW
    assert "password:" not in WORKFLOW
    assert "secrets." not in WORKFLOW


def test_release_publish_is_tag_only_and_manual_for_dispatch() -> None:
    assert "github.ref_type == 'tag'" in WORKFLOW
    assert "inputs.publish == true" in WORKFLOW
    assert "default: false" in WORKFLOW


def test_release_verifies_tag_version_and_runs_distribution_gate() -> None:
    assert "tag {tag} does not match pyproject version" in WORKFLOW
    assert "scripts/verify_distribution.py --dist dist --smoke-install" in WORKFLOW
    assert "actions/attest-build-provenance@" in WORKFLOW
    assert "cyclonedx_py requirements lockfile" in WORKFLOW
