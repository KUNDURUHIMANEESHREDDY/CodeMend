"""Security guardrails for the trusted-code PR-review workflow."""

from __future__ import annotations

from pathlib import Path

from autofix_os.github.pr_review import _added_lines
from autofix_os.github.runner import SubprocessRunner

ROOT = Path(__file__).resolve().parents[2]


def test_pr_review_workflow_checks_out_trusted_main_only() -> None:
    workflow = (ROOT / ".github/workflows/pr-review.yml").read_text(encoding="utf-8")
    assert "pull_request_target:" in workflow
    assert "ref: main" in workflow
    assert "persist-credentials: false" in workflow
    assert "pull-requests: write" in workflow
    assert "contents: read" in workflow
    assert "github.event.pull_request.head.sha" not in workflow
    assert "actions/checkout@v7" in workflow
    assert "github review" in workflow
    assert "--publish" in workflow
    assert "cancel-in-progress: false" in workflow


def test_pr_review_gh_token_scope_is_not_globally_widened() -> None:
    normal = SubprocessRunner(base_env={"GH_TOKEN": "sample-only"})
    assert "GH_TOKEN" not in normal.env
    trusted_review = SubprocessRunner(
        base_env={"GH_TOKEN": "sample-only"},
        env_overrides={"GH_TOKEN": "sample-only"},
    )
    assert trusted_review.env["GH_TOKEN"] == "sample-only"


def test_added_lines_with_three_plus_signs_are_not_misread_as_file_headers() -> None:
    patch = "--- a/app.py\n+++ b/app.py\n@@ -0,0 +1 @@\n+++eval(untrusted)\n"
    assert _added_lines(patch) == [(1, "++eval(untrusted)")]
