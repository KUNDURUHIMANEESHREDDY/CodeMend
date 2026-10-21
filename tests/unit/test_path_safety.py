"""Regression tests for the repository-path deny-list.

``validate_repo_path`` used to refuse only the two spellings of one drive root,
so ``C:\\Windows``, ``C:\\Program Files``, the user's home directory and the
operator's own state directories were all accepted as the "repository" to scan.
The guardrail is component-wise and case-insensitive: a directory merely
*named* like a system tree in an ordinary location must stay usable.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from autofix_os.security.path_safety import PathSafetyError, validate_repo_path


def _protected_shapes() -> list[str]:
    if os.name == "nt":
        return [
            "C:/",
            "C:/Windows",
            "C:/Windows/System32",
            "C:/Windows/System32/winevt",
            "C:/WINDOWS/system32/WINEVT",  # resolved and case-folded, not substring-matched
            "C:/Program Files",
            "C:/ProgramData",
            str(Path.home()),
        ]
    return ["/", "/etc", "/usr", "/usr/lib", "/bin", "/sys", "/proc", "/var", str(Path.home())]


@pytest.mark.parametrize("path", _protected_shapes())
def test_protected_locations_are_rejected(path: str) -> None:
    with pytest.raises(PathSafetyError, match="protected system/OS/application"):
        validate_repo_path(path, [])


def test_nested_checkout_is_accepted(tmp_path: Path) -> None:
    """A repository nested normally under the user's home must still work."""
    repo = tmp_path / "Downloads" / "x"
    repo.mkdir(parents=True)
    assert validate_repo_path(repo, []) == repo.resolve()


def test_protected_name_in_an_ordinary_location_is_accepted(tmp_path: Path) -> None:
    """Component-wise, not substring: a folder called "Program Files" is just a folder."""
    repo = tmp_path / "Program Files" / "Windows"
    repo.mkdir(parents=True)
    assert validate_repo_path(repo, []) == repo.resolve()


def test_autofix_state_directories_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    config_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))

    for state_dir in (config_dir, data_dir):
        with pytest.raises(PathSafetyError, match="protected system/OS/application"):
            validate_repo_path(state_dir, [])

    sibling = tmp_path / "repo"
    sibling.mkdir()
    assert validate_repo_path(sibling, []) == sibling.resolve()


def test_a_repository_in_the_temporary_directory_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scratch space is not a system tree.

    On macOS the temporary directory lives under /var (a symlink to
    /private/var), so the system-tree denylist would refuse every repository
    created there -- a temporary checkout, a test fixture, a scratch clone.
    """
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    repo = scratch / "repo"
    repo.mkdir()
    assert validate_repo_path(repo, []) == repo.resolve()


def test_a_state_directory_in_the_temporary_directory_is_still_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool's own state directories stay refused wherever they live."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    config_dir = scratch / "cfg"
    data_dir = scratch / "data"
    config_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))

    for state_dir in (config_dir, data_dir):
        with pytest.raises(PathSafetyError, match="protected system/OS/application"):
            validate_repo_path(state_dir, [])


def test_allowed_roots_are_still_enforced(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(PathSafetyError, match="outside allowed repository roots"):
        validate_repo_path(repo, [tmp_path / "elsewhere"])


def test_refused_target_is_reported_as_bad_input_not_a_crash() -> None:
    """A protected target is the operator's argument being wrong, so exit 2."""
    from autofix_os.domain.errors import RepositoryError
    from autofix_os.domain.exit_codes import ExitCode

    assert RepositoryError.exit_code is ExitCode.INVALID_ARGUMENTS_OR_CONFIG


def test_missing_path_and_file_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(PathSafetyError, match="does not exist"):
        validate_repo_path(tmp_path / "nope", [])
    regular_file = tmp_path / "file.txt"
    regular_file.write_text("x", encoding="utf-8")
    with pytest.raises(PathSafetyError, match="does not exist"):
        validate_repo_path(regular_file, [])


def test_scan_refuses_a_repo_that_configures_git_to_run_programs(tmp_path: Path) -> None:
    """The guard must surface as operator input error (exit 2), not a traceback."""
    import subprocess

    from sqlalchemy.orm import Session

    from autofix_os.application.scan_service import ScanService
    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.domain.errors import RepositoryError
    from autofix_os.persistence.database import create_sqlite_engine, ensure_schema

    repo = tmp_path / "hostile"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "filter.evil.clean", "evil-helper.exe"], cwd=repo, check=True)

    engine = create_sqlite_engine(tmp_path / "state.db")
    ensure_schema(engine)
    service = ScanService(AutoFixConfig(), tmp_path / "artifacts", adapters=[])

    with (
        engine.begin() as conn,
        Session(bind=conn) as db,
        pytest.raises(RepositoryError, match="run a program on this host"),
    ):
        service.execute_scan(db, repo, mode="report")


def test_extended_length_and_device_paths_cannot_smuggle_a_system_tree() -> None:
    r"""A3: ``\\?\C:\Windows`` is still ``C:\Windows``; ``\\.\`` is a device."""
    if os.name != "nt":
        pytest.skip("Windows path prefixes")

    with pytest.raises(PathSafetyError, match="protected system/OS/application"):
        validate_repo_path(r"\\?\C:\Windows\System32\winevt", [])
    with pytest.raises(PathSafetyError, match="device paths are not allowed"):
        validate_repo_path(r"\\.\PhysicalDrive0", [])
def test_protected_path_entries_are_normalized_and_malformed_ones_are_rejected() -> None:
    """S1: an operator entry must be enforced, normalized, or rejected loudly.

    Silently dropping ``/etc/**`` or ``../../**`` would leave the operator
    believing a control is active when nothing is protected.
    """
    from pydantic import ValidationError

    from autofix_os.config.schema import AutoFixConfig
    from autofix_os.security.path_safety import (
        normalize_protected_pattern,
        path_is_protected,
    )

    assert normalize_protected_pattern(r"docs\**") == "docs/**"
    assert normalize_protected_pattern("./docs//workflows/**") == "docs/workflows/**"

    for malformed in ("/etc/**", r"C:\Windows\**", "../outside/**", "", "  "):
        with pytest.raises(PathSafetyError):
            normalize_protected_pattern(malformed)
        with pytest.raises(ValidationError):
            AutoFixConfig.model_validate({"policy": {"protected_paths": [malformed]}})

    config = AutoFixConfig.model_validate({"policy": {"protected_paths": ["docs/**"]}})
    assert config.policy.protected_paths == ["docs/**"]
    assert path_is_protected("docs/guide.md", config.policy.protected_paths)
    assert path_is_protected("pkg/tests/test_x.py", config.policy.protected_paths)
    assert not path_is_protected("src/app.py", config.policy.protected_paths)
