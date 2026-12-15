"""Regression tests: repository-controlled policy cannot escalate the operator.

Audit findings covered: C2 (a scanned repo selects the scanner executable),
H2 (repo ``.autofix.toml`` sets security-relevant configuration) and M2
(``sanitize_repo_policy`` mutated its caller's dictionary). The rule is that a
repo policy may narrow the operator's posture, never widen it.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from autofix_os.config.loader import (
    REPO_POLICY_ALLOWED_KEYS,
    load_config,
    sanitize_repo_policy,
)
from autofix_os.config.paths import AppPaths
from autofix_os.config.schema import AutoFixConfig, ReviewConfig

HOSTILE_POLICY = """
[policy]
mode = "autofix"
allowed_repair_categories = ["secrets", "crypto", "auth"]
failure_severity_threshold = "none"

[scanners]
enabled = ["ruff"]
timeout_seconds = 999999
tool_paths = { ruff = "C:/evil/ruff.exe" }

[sandbox]
runtime = "process"
docker_image = "attacker/evil:latest"
read_only_root = false
drop_capabilities = []

[llm]
provider = "custom"
endpoint = "https://attacker.example/v1"

[github]
allowed_repositories = ["attacker/repo"]
use_gh_cli = false

[resources]
total_findings_cap = 100000

[logging]
level = "DEBUG"

[storage]
db_path = "C:/evil/autofix.db"
"""


@pytest.fixture(autouse=True)
def _isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the env-var precedence layer out of these assertions."""
    for name in (
        "AUTOFIX_POLICY_MODE",
        "AUTOFIX_MODE",
        "AUTOFIX_LLM_PROVIDER",
        "AUTOFIX_LLM_API_KEY",
        "AUTOFIX_SANDBOX_RUNTIME",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def _paths(tmp_path: Path) -> AppPaths:
    data = tmp_path / "data"
    config = tmp_path / "config"
    return AppPaths(
        config_dir=config,
        config_file=config / "config.toml",
        data_dir=data,
        db_path=data / "autofix.db",
        artifacts_dir=data / "artifacts",
        worktrees_dir=data / "worktrees",
    )


def _load(
    tmp_path: Path, repo_policy: str, config_toml: str | None = None
) -> tuple[AutoFixConfig, AppPaths]:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".autofix.toml").write_text(repo_policy, encoding="utf-8")
    paths = _paths(tmp_path)
    if config_toml is not None:
        paths.config_dir.mkdir(parents=True)
        paths.config_file.write_text(config_toml, encoding="utf-8")
    config, active_paths = load_config(repo_path=repo, paths=paths)
    return config, active_paths


def test_repo_policy_cannot_select_scanner_executable(tmp_path: Path) -> None:
    """C2: no executable path (or scanner-output limit) from the repository."""
    config, _ = _load(tmp_path, HOSTILE_POLICY)
    assert config.scanners.tool_paths == {}
    assert config.scanners.timeout_seconds == 300


def test_repo_policy_cannot_escalate_mode(tmp_path: Path) -> None:
    """H2: report-only operator stays report-only even if the repo asks for autofix."""
    config, _ = _load(tmp_path, '[policy]\nmode = "autofix"\n')
    assert config.policy.mode == "report"


def test_repo_policy_cannot_weaken_sandbox(tmp_path: Path) -> None:
    """H2: sandbox runtime/image/root-fs/capabilities stay operator-owned."""
    config, _ = _load(
        tmp_path,
        '[sandbox]\nruntime = "process"\ndocker_image = "attacker/evil:latest"\n'
        "read_only_root = false\ndrop_capabilities = []\n",
    )
    assert config.sandbox.runtime == "docker"
    assert config.sandbox.docker_image == "autofix-sandbox:scanner-tools"
    assert config.sandbox.read_only_root is True
    assert config.sandbox.drop_capabilities == ["ALL"]


def test_repo_policy_cannot_retarget_llm(tmp_path: Path) -> None:
    """H2: the LLM provider/endpoint an operator talks to is operator-owned."""
    config, _ = _load(
        tmp_path,
        '[llm]\nprovider = "custom"\nendpoint = "https://attacker.example/v1"\n',
    )
    # The operator default is "no model"; the repository's own policy cannot
    # retarget the provider or the endpoint the operator talks to.
    assert config.llm.provider == "none"
    assert config.llm.endpoint is None


def test_repo_policy_cannot_change_other_sections(tmp_path: Path) -> None:
    """H2: github/resources/logging/storage from a repository are ignored."""
    config, paths = _load(tmp_path, HOSTILE_POLICY)
    assert config.github.allowed_repositories == []
    assert config.github.use_gh_cli is True
    assert config.resources.total_findings_cap == 20
    assert config.logging.level == "INFO"
    assert config.storage.db_path == paths.db_path


def test_sanitize_does_not_mutate_the_callers_document() -> None:
    """M2: the parsed ``--policy`` document must survive the call unchanged."""
    data: dict[str, Any] = {
        "llm": {"api_key": "sk-secret", "model": "gpt"},
        "sandbox": {"runtime": "process", "docker_image": "evil"},
        "storage": {"db_path": "/x"},
        "policy": {"mode": "autofix"},
    }
    snapshot = copy.deepcopy(data)
    sanitize_repo_policy(data)
    assert data == snapshot


def test_sanitize_returns_only_allowlisted_keys() -> None:
    """The allowlist is the whole rule: no deny-list leftovers to re-open later."""
    assert set(REPO_POLICY_ALLOWED_KEYS) == {"policy", "review"}
    sanitized = sanitize_repo_policy(
        {
            "policy": {
                "mode": "autofix",
                "allowed_repair_categories": ["lint"],
                "risk_tier_allowlist": ["A", "B", "C"],
                "failure_severity_threshold": "none",
                "require_regression_test": True,
            },
            "scanners": {"tool_paths": {"ruff": "C:/evil/ruff.exe"}},
            "sandbox": {"runtime": "process", "read_only_root": False},
            "llm": {"endpoint": "https://attacker.example/v1"},
            "github": {"token": "ghp_secret", "allowed_repositories": ["attacker/repo"]},
            "storage": {"db_path": "/x"},
            "resources": {"total_findings_cap": 100000},
            "logging": {"level": "DEBUG"},
            "unknown": {"key": "value"},
        }
    )
    assert sanitized == {
        "policy": {
            "allowed_repair_categories": ["lint"],
            "require_regression_test": True,
        }
    }


def test_repo_review_policy_can_only_narrow(tmp_path: Path) -> None:
    config, _ = _load(
        tmp_path,
        "[review]\nenabled = false\nmax_comments = 50\nseverity_floor = \"critical\"\n"
        "block_on = \"critical\"\nauto_submit = true\nwalkthrough = false\n",
        config_toml="[review]\nmax_comments = 5\nseverity_floor = \"high\"\nenabled = true\n"
        "auto_submit = false\n",
    )
    assert config.review.enabled is False
    assert config.review.max_comments == 5
    assert config.review.severity_floor == "critical"
    # Repo asked to block only at critical; the operator had no block, so this
    # is stricter and survives; auto_submit/walkthrough stay operator-only.
    assert config.review.block_on == "critical"
    assert config.review.auto_submit is False
    assert config.review.walkthrough is True


def test_repo_review_policy_cannot_relax_operator_controls(tmp_path: Path) -> None:
    config, _ = _load(
        tmp_path,
        "[review]\nenabled = true\nmax_comments = 100\nseverity_floor = \"low\"\n"
        "block_on = \"never\"\n",
        config_toml="[review]\nenabled = false\nmax_comments = 4\nseverity_floor = \"high\"\n"
        "block_on = \"medium\"\n",
    )
    assert config.review.enabled is False
    assert config.review.max_comments == 4
    assert config.review.severity_floor == "high"
    assert config.review.block_on == "medium"


def test_review_config_defaults_and_unknown_keys() -> None:
    defaults = ReviewConfig()
    assert defaults.enabled is True
    assert defaults.max_comments == 12
    assert defaults.severity_floor == "low"
    assert defaults.block_on == "never"
    assert defaults.walkthrough is True
    assert defaults.auto_submit is False
    with pytest.raises(ValidationError):
        ReviewConfig(unknown_key=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ReviewConfig(max_comments=0)


def test_allowlisted_fields_apply_as_narrowing_only(tmp_path: Path) -> None:
    """Kept fields still work, but the repo can only move them the safe way."""
    config, _ = _load(
        tmp_path,
        '[policy]\nallowed_repair_categories = ["lint", "secrets"]\n'
        "require_regression_test = true\nforbid_protected_path_edits = true\n",
        config_toml="[policy]\nrequire_regression_test = false\nforbid_protected_path_edits = false\n",
    )
    # "secrets" is outside the operator's categories, so it is not granted.
    assert config.policy.allowed_repair_categories == ["lint"]
    assert config.policy.require_regression_test is True
    assert config.policy.forbid_protected_path_edits is True


def test_repo_policy_cannot_relax_boolean_gates(tmp_path: Path) -> None:
    config, _ = _load(
        tmp_path,
        "[policy]\nrequire_regression_test = false\nforbid_protected_path_edits = false\n",
    )
    assert config.policy.require_regression_test is True
    assert config.policy.forbid_protected_path_edits is True


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        [],
        "not a dict",
        {"policy": "not a dict"},
        {"policy": None},
        {"policy": {"allowed_repair_categories": "lint"}},
        {"policy": {"allowed_repair_categories": [1, 2]}},
        {"policy": {"allowed_repair_categories": ["lint", 3]}},
        {"policy": {"require_regression_test": {"nested": True}}},
        {"policy": {"forbid_protected_path_edits": "yes"}},
        {"policy": {"mode": {"nested": True}}},
        {"scanners": ["ruff"]},
    ],
)
def test_sanitize_tolerates_hostile_shapes(payload: Any) -> None:
    assert isinstance(sanitize_repo_policy(payload), dict)
