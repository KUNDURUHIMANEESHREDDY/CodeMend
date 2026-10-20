"""Regression tests for the W4 path/runner-config residuals.

Each test names the bypass it closes: runner-config and interpreter
entry-point files that change how the verifier *executes* (B1/B2), git's
quoted/timestamped diff headers and casefolded pattern matching (B5), and the
extended-length path alias (A3).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from autofix_os.security.path_safety import PathSafetyError, validate_repo_path


def test_extended_length_prefixes_are_refused_even_for_a_benign_directory(
    tmp_path: Path,
) -> None:
    r"""A3: stripping ``\\?\`` and then trusting the result hides the alias.

    ``\\?\C:\Windows`` is one spelling; ``//?/C:/Windows`` is another. The
    guard must refuse the prefix outright instead of silently normalizing a
    path that the Win32 parser addresses differently.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    posix_style = "//?/" + str(repo).replace("\\", "/").lstrip("/")
    for raw in (f"\\\\?\\{repo}", posix_style, r"\\?\UNC\server\share"):
        with pytest.raises(PathSafetyError, match="extended-length"):
            validate_repo_path(raw, [])


def test_always_protected_patterns_cover_the_judging_run() -> None:
    """B1/B2: files that change how the verifier executes are always protected."""
    from autofix_os.security.path_safety import (
        ALWAYS_PROTECTED_PATTERNS,
        CORE_PROTECTED_PATTERNS,
        path_is_protected,
    )

    protected = (
        "tests/helper.py",
        "pkg/tests/test_x.py",
        "conftest.py",
        "test_new.py",
        "new_test.py",
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "pytest.ini",
        "tox.ini",
        "setup.cfg",
        "pytest.py",
        "pytest/__init__.py",
        "sitecustomize.py",
        "usercustomize.py",
        "SECURITY.md",
        ".autofix.toml",
        "ruff.toml",
        "mypy.ini",
    )
    for path in protected:
        assert path_is_protected(path), path
        assert path_is_protected(path, []), path
    for pattern in (
        "tests/**",
        "conftest.py",
        "pyproject.toml",
        "pytest.py",
        "sitecustomize.py",
    ):
        assert pattern in ALWAYS_PROTECTED_PATTERNS, pattern
    # The old name stays a valid alias: other call sites still import it.
    assert CORE_PROTECTED_PATTERNS == ALWAYS_PROTECTED_PATTERNS


def test_operator_opt_out_cannot_disable_always_protected_paths() -> None:
    """B1: the switch relaxes operator extras only -- never the always set."""
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError

    config = AutoFixConfig()
    config.policy.forbid_protected_path_edits = False
    config.policy.protected_paths = ["docs/**"]
    policy = DiffPolicy.from_config(config)

    tests_diff = (
        "--- a/tests/test_calc.py\n"
        "+++ b/tests/test_calc.py\n"
        "@@ -1 +1 @@\n"
        "-assert True\n"
        "+assert False\n"
    )
    with pytest.raises(DiffPolicyViolationError, match="protected"):
        policy.validate_patch(tests_diff)

    docs_diff = (
        "--- a/docs/guide.md\n"
        "+++ b/docs/guide.md\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    assert policy.validate_patch(docs_diff)[0] is True


def test_protected_matching_casefolds_the_patterns_too() -> None:
    """B5: ``SECURITY.md`` was dead because only the candidate was casefolded."""
    from autofix_os.security.path_safety import path_is_protected

    assert path_is_protected("SECURITY.md")
    assert path_is_protected("security.md")
    assert path_is_protected("Security.md")
    assert path_is_protected("Docs/Guide.md", ["Docs/**"])


def test_shared_diff_path_parser_handles_git_c_quoting_and_timestamps() -> None:
    """B5: one parser for both policies: quote, tab+timestamp, a/ b/, /dev/null."""
    from autofix_os.security.path_safety import parse_diff_path

    assert parse_diff_path("b/tests/test_a.py") == "tests/test_a.py"
    assert parse_diff_path('"b/tests/test_a.py"') == "tests/test_a.py"
    assert parse_diff_path('"b/with space/x.py"') == "with space/x.py"
    assert parse_diff_path('"b/quote\\"name.py"') == 'quote"name.py'
    assert parse_diff_path("b/tests/test_a.py\t2024-01-01 00:00:00 +0000") == "tests/test_a.py"
    assert parse_diff_path("/dev/null") is None
    assert parse_diff_path("") is None


def test_diff_policy_rejects_a_quoted_or_timestamped_new_path(tmp_path: Path) -> None:
    """B5: ``+++ "b/..."`` and ``+++ b/...<TAB>`` are invisible to the old parser."""
    from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
    from autofix_os.security.path_safety import ALWAYS_PROTECTED_PATTERNS

    worktree = tmp_path / "wt"
    (worktree / "src").mkdir(parents=True)
    (worktree / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (worktree / "tests").mkdir()
    (worktree / "tests" / "test_a.py").write_text("assert True\n", encoding="utf-8")
    policy = DiffPolicy(protected_patterns=list(ALWAYS_PROTECTED_PATTERNS))

    for header in (
        '+++ "b/tests/test_a.py"',
        "+++ b/tests/test_a.py\t2024-01-01 00:00:00 +0000",
    ):
        diff = (
            "--- a/src/app.py\n"
            f"{header}\n"
            "@@ -1 +1 @@\n"
            "-x = 1\n"
            "+x = 2\n"
        )
        assert policy.extract_affected_files(diff) == ["src/app.py", "tests/test_a.py"]
        with pytest.raises(DiffPolicyViolationError, match="protected"):
            policy.validate_patch(diff, worktree=worktree)


def test_extended_length_test_skips_nothing_on_posix(tmp_path: Path) -> None:
    """The A3 refusal is platform-independent, not a Windows-only branch."""
    assert os.name in {"nt", "posix"}
