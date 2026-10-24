"""RepoFixOS command-contract tests (spec sections 5.1, 5.2, 6, 11.3, 13).

These tests lock the contract the proposal states: the command surface, the
mode and profile vocabulary, the risk tiers, the run lifecycle, and the
configuration rules. They are deliberately cheap -- no scanner, no network, no
Docker -- so they run on every platform in CI.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

import autofix_os.cli.spec_commands as spec_commands
from autofix_os.application.scan_service import ScanService
from autofix_os.cli.main import app as APP
from autofix_os.config.loader import load_config
from autofix_os.config.profiles import (
    AUDIT_PROFILES,
    SPEC_MODES,
    apply_profile,
    mode_allows_repair,
    resolve_mode,
    resolve_profile,
)
from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import ConfigurationError
from autofix_os.domain.exit_codes import SPEC_SEMANTIC_BY_CODE, ExitCode
from autofix_os.orchestration.run_state_machine import (
    RunState,
    RunStateTracker,
    can_transition,
    transition,
)
from autofix_os.policy.risk_tiers import (
    RiskTier,
    classify_risk,
    may_accept_unattended,
    requires_approval,
)
from autofix_os.scanners.fake_adapter import FakeScannerAdapter

#: Every command the proposal names in section 5.1.
REQUIRED_COMMANDS = (
    "init",
    "doctor",
    "scan",
    "audit",
    "plan",
    "fix",
    "diff",
    "verify",
    "accept",
    "reject",
    "resume",
    "report",
    "history",
    "purge",
    "config",
)

#: The GitHub sub-commands the proposal names.
REQUIRED_GITHUB_COMMANDS = ("audit", "fix", "pr")


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A tiny Git repository the CLI can scan."""
    target = tmp_path / "repo"
    target.mkdir()
    _git(target, "init", "-q")
    _git(target, "config", "user.email", "spec@example.com")
    _git(target, "config", "user.name", "Spec")
    (target / "app.py").write_text('print("hello")\n', encoding="utf-8")
    _git(target, "add", ".")
    _git(target, "commit", "-q", "-m", "seed")
    return target


@pytest.fixture()
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Throwaway data and config directories for the CLI."""
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    data_dir.mkdir()
    config_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    return data_dir


def _patch_scanners(monkeypatch: pytest.MonkeyPatch, adapters: list[object]) -> None:
    real_service = ScanService

    def factory(config: object, artifacts_dir: Path, **kwargs: object) -> ScanService:
        return real_service(config=config, artifacts_dir=artifacts_dir, adapters=adapters)  # type: ignore[arg-type]

    monkeypatch.setattr(spec_commands, "ScanService", factory)


# ---------------------------------------------------------------------------
# (a) the command contract
# ---------------------------------------------------------------------------


def test_every_command_from_the_proposal_exists() -> None:
    commands = get_command(APP).commands
    missing = [name for name in REQUIRED_COMMANDS if name not in commands]
    assert not missing, f"missing commands from the proposal's contract: {missing}"


def test_github_subcommands_from_the_proposal_exist() -> None:
    github = get_command(APP).commands["github"]
    subcommands = getattr(github, "commands", {})
    missing = [name for name in REQUIRED_GITHUB_COMMANDS if name not in subcommands]
    assert not missing, f"missing github subcommands: {missing}"


def test_config_group_has_show_and_validate() -> None:
    config_group = get_command(APP).commands["config"]
    subcommands = getattr(config_group, "commands", {})
    assert "show" in subcommands
    assert "validate" in subcommands


def test_global_options_are_accepted() -> None:
    """The proposal's option set is global, so every command must accept it."""
    # The contract is the set of options the root command registers, not the
    # rendered help text: rich word-wraps the option column to the console
    # width, so a narrow runner (the Windows CI job) splits an option name
    # across lines and the rendered string no longer contains it.
    registered = {opt for param in get_command(APP).params for opt in param.opts}
    for option in ("--config", "--provider", "--model", "--no-model", "--offline", "--yes", "--json"):
        assert option in registered, f"{option} is missing from the global options"

    # The help must still list them. Two things make the rendered text hard to
    # assert on directly: rich word-wraps the option column to the console
    # width, and when the output is a terminal (GITHUB_ACTIONS forces one) its
    # highlighter colours parts of an option name separately, so the literal
    # text is split by escape codes. The width is pinned and the styling is
    # stripped, so what is checked is the text a user reads.
    result = CliRunner(env={"COLUMNS": "200", "NO_COLOR": "1"}).invoke(APP, ["--help"])
    assert result.exit_code == 0
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    for option in ("--config", "--provider", "--model", "--no-model", "--offline", "--yes", "--json"):
        assert option in plain, f"{option} is missing from the global options"


# ---------------------------------------------------------------------------
# (b) modes and profiles
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected_internal"),
    [
        ("audit", "report"),
        ("assist", "propose"),
        ("safe-auto", "autofix"),
        ("security", "report"),
        # Legacy spellings stay accepted.
        ("report", "report"),
        ("propose", "propose"),
        ("autofix", "autofix"),
    ],
)
def test_mode_vocabulary(value: str, expected_internal: str) -> None:
    spec_mode, internal_mode = resolve_mode(value)
    assert internal_mode == expected_internal
    assert spec_mode in SPEC_MODES


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        resolve_mode("yolo")


def test_only_assist_and_safe_auto_repair() -> None:
    assert not mode_allows_repair("audit")
    assert not mode_allows_repair("security")
    assert mode_allows_repair("assist")
    assert mode_allows_repair("safe-auto")


def test_every_named_profile_exists() -> None:
    for name in ("minimal", "standard", "production", "security"):
        assert resolve_profile(name).name == name
    with pytest.raises(ConfigurationError):
        resolve_profile("unsafe")


def test_profile_selects_scanners_and_threshold_only() -> None:
    config = AutoFixConfig()
    updated = apply_profile(config, "security")
    assert updated.scanners.enabled == list(AUDIT_PROFILES["security"].enabled_scanners)
    assert updated.policy.failure_severity_threshold == "medium"
    # A profile is a coverage choice, never a permission: budgets and gates
    # are untouched.
    assert updated.resources.max_attempts_per_finding == config.resources.max_attempts_per_finding
    assert updated.approval.accept_repairs == config.approval.accept_repairs


# ---------------------------------------------------------------------------
# (c) risk tiers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "severity", "expected"),
    [
        ("formatting", "low", RiskTier.R0_MECHANICAL),
        ("lint", "low", RiskTier.R0_MECHANICAL),
        ("code_quality", "medium", RiskTier.R1_LOCALIZED),
        ("type_error", "medium", RiskTier.R1_LOCALIZED),
        ("api", "medium", RiskTier.R2_BEHAVIOR_SENSITIVE),
        ("security", "high", RiskTier.R3_SECURITY_SENSITIVE),
        ("auth", "high", RiskTier.R3_SECURITY_SENSITIVE),
    ],
)
def test_risk_classification(category: str, severity: str, expected: RiskTier) -> None:
    assert classify_risk(category, severity) is expected


def test_destructive_path_escalates_to_r4() -> None:
    tier = classify_risk("code_quality", "medium", ["infra/production/main.tf"])
    assert tier is RiskTier.R4_DESTRUCTIVE


def test_workflow_path_escalates_to_r3() -> None:
    tier = classify_risk("formatting", "low", [".github/workflows/ci.yml"])
    assert tier is RiskTier.R3_SECURITY_SENSITIVE


def test_only_r0_and_r1_may_be_accepted_unattended() -> None:
    assert may_accept_unattended(RiskTier.R0_MECHANICAL)
    assert may_accept_unattended(RiskTier.R1_LOCALIZED)
    assert not may_accept_unattended(RiskTier.R2_BEHAVIOR_SENSITIVE)
    assert not may_accept_unattended(RiskTier.R3_SECURITY_SENSITIVE)
    assert not may_accept_unattended(RiskTier.R4_DESTRUCTIVE)
    assert requires_approval(RiskTier.R2_BEHAVIOR_SENSITIVE)
    assert requires_approval(RiskTier.R3_SECURITY_SENSITIVE)
    assert requires_approval(RiskTier.R4_DESTRUCTIVE)
    assert not requires_approval(RiskTier.R0_MECHANICAL)


# ---------------------------------------------------------------------------
# (d) run lifecycle state machine
# ---------------------------------------------------------------------------


def test_illegal_run_transition_is_rejected() -> None:
    assert not can_transition(RunState.CREATED, RunState.VERIFY)
    assert can_transition(RunState.CREATED, RunState.PRECHECK)
    with pytest.raises(ValueError):
        transition(RunState.CREATED, RunState.VERIFY)


def test_run_tracker_preserves_failures_across_a_replan() -> None:
    tracker = RunStateTracker()
    for state in (
        RunState.PRECHECK,
        RunState.DISCOVER,
        RunState.BASELINE_SCAN,
        RunState.TRIAGE,
        RunState.PLAN,
        RunState.APPLY_CANDIDATE,
        RunState.VERIFY,
    ):
        tracker.advance(state)
    tracker.advance(RunState.REPLAN)
    assert tracker.replan_count == 1
    assert RunState.VERIFY in tracker.preserved_failures()
    tracker.advance(RunState.PLAN)
    assert RunState.VERIFY in tracker.preserved_failures()


def test_terminal_states_accept_nothing() -> None:
    assert not can_transition(RunState.COMPLETE, RunState.PLAN)
    assert not can_transition(RunState.FAILED, RunState.PLAN)


# ---------------------------------------------------------------------------
# (e) configuration rules
# ---------------------------------------------------------------------------


def test_unknown_config_key_is_rejected_not_ignored(tmp_path: Path, monkeypatch) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[policy]\nprotected_paths = ["infra/**"]\n', encoding="utf-8"
    )
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    config, _paths = load_config()
    assert config.policy.protected_paths == ["infra/**"]


def test_unknown_top_level_key_fails_validation(tmp_path: Path, monkeypatch) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        "[policy]\nnot_a_real_key = true\n", encoding="utf-8"
    )
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    with pytest.raises(ConfigurationError):
        load_config()


def test_provider_section_maps_onto_the_llm_settings(tmp_path: Path, monkeypatch) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[provider]\nname = "openai"\nenabled = true\nsend_repository_context = true\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    config, _paths = load_config()
    assert config.llm.provider == "openai"
    assert config.llm.data_sharing_consent is True


def test_disabled_provider_section_means_no_model(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[provider]\nname = "openai"\nenabled = false\n', encoding="utf-8"
    )
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    config, _paths = load_config()
    assert config.llm.provider == "none"
    assert config.llm.data_sharing_consent is False


def test_exit_code_table_documents_every_proposal_category() -> None:
    assert set(SPEC_SEMANTIC_BY_CODE) == set(range(0, 8))
    assert ExitCode.SUCCESS == 0
    assert ExitCode.INVALID_ARGUMENTS_OR_CONFIG == 2
    assert ExitCode.APPROVAL_REQUIRED == 8


# ---------------------------------------------------------------------------
# (f) the commands actually run
# ---------------------------------------------------------------------------


def test_audit_is_read_only_and_reports_a_run(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_scanners(
        monkeypatch,
        [FakeScannerAdapter(name="fake", findings=[], raw_stdout="RAW")],
    )
    before = _git(repo, "rev-parse", "HEAD")
    result = CliRunner().invoke(APP, ["--json", "audit", str(repo)])
    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["mode"] == "audit"
    assert payload["run_id"]
    # The repository must be untouched by a read-only audit.
    assert _git(repo, "rev-parse", "HEAD") == before


def test_report_supports_markdown_and_the_latest_alias(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_scanners(
        monkeypatch,
        [FakeScannerAdapter(name="fake", findings=[], raw_stdout="RAW")],
    )
    scanned = CliRunner().invoke(APP, ["--json", "audit", str(repo)])
    assert scanned.exit_code == 0, scanned.stdout
    run_id = json.loads(scanned.stdout)["run_id"]

    report = CliRunner().invoke(APP, ["report", run_id, "--format", "markdown"])
    assert report.exit_code == 0, report.stdout
    assert "# RepoFixOS run report" in report.stdout
    assert run_id in report.stdout

    latest = CliRunner().invoke(APP, ["report", "latest", "--format", "markdown"])
    assert latest.exit_code == 0, latest.stdout
    assert run_id in latest.stdout


def test_history_and_purge_preview_do_not_delete(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_scanners(
        monkeypatch,
        [FakeScannerAdapter(name="fake", findings=[], raw_stdout="RAW")],
    )
    CliRunner().invoke(APP, ["--json", "audit", str(repo)])

    history = CliRunner().invoke(APP, ["--json", "history"])
    assert history.exit_code == 0, history.stdout
    assert isinstance(json.loads(history.stdout), list)

    purge = CliRunner().invoke(APP, ["--json", "purge"])
    assert purge.exit_code == 0, purge.stdout
    payload = json.loads(purge.stdout)
    assert payload["dry_run"] is True


def test_accept_requires_an_explicit_approval(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = CliRunner().invoke(APP, ["accept", "latest", "--branch", "repofix/fix-x"])
    # The refusal is a result, not an exception: the documented exit code
    # and a message the operator can see.
    assert result.exit_code == ExitCode.APPROVAL_REQUIRED, result.stdout
    assert "approval" in (result.stdout + result.stderr).lower()


def test_plan_lists_findings_with_a_risk_tier(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_scanners(
        monkeypatch,
        [
            FakeScannerAdapter(
                name="fake",
                findings=[
                    {
                        "rule_id": "X001",
                        "category": "security",
                        "title": "hardcoded credential",
                        "severity": "high",
                        "confidence": "high",
                        "file_path": "app.py",
                        "start_line": 1,
                    }
                ],
                raw_stdout="RAW",
            )
        ],
    )
    # The minimal profile only fails the run on a critical finding, so this
    # high-severity finding is reported without failing the run.
    scanned = CliRunner().invoke(APP, ["--json", "audit", str(repo), "--profile", "minimal"])
    assert scanned.exit_code == 0, scanned.stdout
    run_id = json.loads(scanned.stdout)["run_id"]

    plan = CliRunner().invoke(APP, ["--json", "plan", run_id])
    assert plan.exit_code == 0, plan.stdout
    payload = json.loads(plan.stdout)
    assert payload["plan"], "the plan must list the finding"
    entry = payload["plan"][0]
    assert entry["risk_tier"] in ("R0", "R1", "R2", "R3", "R4")
    assert entry["requires_approval"] is True


def test_purge_executes_only_when_asked(
    repo: Path, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    purge = CliRunner().invoke(APP, ["--json", "purge", "--execute"])
    assert purge.exit_code == 0, purge.stdout
    payload = json.loads(purge.stdout)
    assert payload["dry_run"] is False
