"""Local (no-network) diff review: git worktree/index/branch review with the
same heuristics as the GitHub PR reviewer."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from autofix_os.cli.main import app as APP
from autofix_os.review_local import LocalReviewError, review_local_diff


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t",
         "-c", "core.autocrlf=false", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "app.py").write_text("def handler():\n    return 'ok'\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    return repo


def test_worktree_diff_flags_added_eval(repo: Path) -> None:
    (repo / "app.py").write_text(
        "def handler():\n    return eval(user_input)\n", encoding="utf-8"
    )
    report = review_local_diff(repo)
    assert [(f.rule_id, f.line) for f in report.findings] == [("python-eval", 2)]
    assert report.repository.startswith("local/")
    assert report.number == 0
    assert report.walkthrough


def test_staged_diff_reviews_index_not_worktree(repo: Path) -> None:
    (repo / "app.py").write_text(
        "def handler():\n    return eval(user_input)\n", encoding="utf-8"
    )
    report = review_local_diff(repo, staged=True)
    assert report.findings == []  # nothing staged yet
    git(repo, "add", "app.py")
    report = review_local_diff(repo, staged=True)
    assert [f.rule_id for f in report.findings] == ["python-eval"]


def test_base_ref_reviews_branch_against_merge_base(repo: Path) -> None:
    git(repo, "checkout", "-qb", "feature")
    (repo / "app.py").write_text(
        "def handler():\n    return eval(user_input)\n", encoding="utf-8"
    )
    git(repo, "commit", "-qam", "introduce eval")
    report = review_local_diff(repo, base="HEAD~1")
    assert [f.rule_id for f in report.findings] == ["python-eval"]
    # Worktree is clean, so a default (worktree) review finds nothing.
    assert review_local_diff(repo).findings == []


def test_quoted_fixture_is_not_flagged(repo: Path) -> None:
    (repo / "app.py").write_text(
        'SAMPLE = "eval(untrusted)"\n', encoding="utf-8"
    )
    report = review_local_diff(repo)
    assert report.findings == []


def test_max_findings_caps_output(repo: Path) -> None:
    body = "\n".join(f"eval(var_{i})" for i in range(5)) + "\n"
    (repo / "many.py").write_text(body, encoding="utf-8")
    # Untracked files are invisible to `git diff HEAD`; stage to review them.
    git(repo, "add", "many.py")
    report = review_local_diff(repo, staged=True, max_findings=2)
    assert len(report.findings) == 2


def test_not_a_repo_fails_cleanly(tmp_path: Path) -> None:
    with pytest.raises(LocalReviewError):
        review_local_diff(tmp_path)


def test_cli_local_review_honours_repo_review_config(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    config_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    (repo / "many.py").write_text(
        "\n".join(f"eval(var_{i})" for i in range(4)) + "\n", encoding="utf-8"
    )
    git(repo, "add", "many.py")
    (repo / ".autofix.toml").write_text(
        "[review]\nmax_comments = 2\n", encoding="utf-8"
    )
    result = CliRunner().invoke(APP, ["review", "--local", "--path", str(repo), "--staged"])
    assert result.exit_code == 0, result.output
    assert "2 potential finding(s)" in result.output

    (repo / ".autofix.toml").write_text(
        "[review]\nseverity_floor = \"high\"\n", encoding="utf-8"
    )
    result = CliRunner().invoke(APP, ["review", "--local", "--path", str(repo), "--staged"])
    assert result.exit_code == 0, result.output
    assert "0 potential finding(s)" in result.output

    (repo / ".autofix.toml").write_text("[review]\nenabled = false\n", encoding="utf-8")
    result = CliRunner().invoke(APP, ["review", "--local", "--path", str(repo), "--staged"])
    assert result.exit_code == 0, result.output
    assert "Review disabled" in result.output


def test_repo_with_program_executing_git_config_is_refused(repo: Path) -> None:
    # diff.external makes git run an arbitrary program taken from repo config.
    git(repo, "config", "diff.external", "attack-script")
    with pytest.raises(LocalReviewError, match="diff.external"):
        review_local_diff(repo)


def test_deleted_python_file_produces_no_crash(repo: Path) -> None:
    git(repo, "rm", "-q", "app.py")
    git(repo, "commit", "-qm", "remove app")
    report = review_local_diff(repo, base="HEAD~1")
    assert report.findings == []
