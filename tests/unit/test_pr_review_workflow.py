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
    assert "checks: write" in workflow
    assert "contents: read" in workflow
    assert "github.event.pull_request.head.sha" not in workflow
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "uses: ./.github/actions/codemend-review" in workflow
    # Posting is opt-in: the publish input is gated on an explicit variable,
    # so the default action is preview-only and cannot comment without consent.
    assert "CODEMEND_ENABLE_PR_COMMENTS" in workflow
    assert "ENABLE_PR_COMMENTS" in workflow
    assert "== 'true'" in workflow
    assert "cancel-in-progress: false" in workflow


def test_codemend_review_action_is_composite_and_never_touches_pr_head() -> None:
    action = (ROOT / ".github/actions/codemend-review/action.yml").read_text(encoding="utf-8")
    assert "using: composite" in action
    assert "python -m autofix_os.cli.main" in action
    assert "review \"$REVIEW_REPOSITORY\" \"$REVIEW_PR_NUMBER\"" in action
    # --publish only appears behind the explicit publish input branch.
    assert 'if [ "$REVIEW_PUBLISH" = "true" ]' in action
    assert "args+=(--publish)" in action
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in action
    assert "github.event.pull_request.head.sha" not in action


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
