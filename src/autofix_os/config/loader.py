"""Configuration loader supporting hierarchical precedence and validation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import tomlkit

from autofix_os.config.paths import AppPaths, get_default_paths
from autofix_os.config.schema import REVIEW_SEVERITIES, AutoFixConfig
from autofix_os.domain.errors import ConfigurationError
from autofix_os.security.file_modes import secure_file

# A repository-controlled policy may *narrow* the operator's posture, never widen
# it. Only the (section, key) pairs listed here survive the merge; everything else
# -- policy.mode, the risk-tier/severity bar, scanners.*, sandbox.*, storage.*,
# llm.*, github.*, resources.*, logging.* -- is operator-only, because changing it
# alters what executes, with which credentials, or against which destination.
REPO_POLICY_ALLOWED_KEYS: dict[str, frozenset[str]] = {
    "policy": frozenset(
        {
            # Fewer classes of fix; intersected with the operator's list below.
            "allowed_repair_categories",
            # Tighten-only audit gates: a repo may demand more evidence, never less.
            "require_regression_test",
            "forbid_protected_path_edits",
        }
    ),
    # Review knobs a repository may only narrow: disable review, lower the
    # comment cap, raise the severity floor, or make the check stricter.
    # ``walkthrough`` and ``auto_submit`` stay operator-only: a repository can
    # neither hide output nor authorize publication on its own.
    "review": frozenset(
        {"enabled", "max_comments", "severity_floor", "block_on"}
    ),
}

_REVIEW_SEVERITY_RANK = {name: rank for rank, name in enumerate(REVIEW_SEVERITIES)}
#: Tighter blocking is a *lower* severity threshold; ``never`` is the loosest.
_REVIEW_BLOCK_RANK = {
    "never": len(REVIEW_SEVERITIES),
    **{name: rank for rank, name in enumerate(REVIEW_SEVERITIES)},
}


def _deep_update(base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    for key, value in update.items():
        if isinstance(value, dict) and key in base and isinstance(base[key], dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def load_toml_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        content = path.read_text(encoding="utf-8")
        parsed = tomlkit.parse(content)
        return parsed.unwrap()
    except Exception as exc:
        raise ConfigurationError(f"Failed to parse config file at {path}: {exc}") from exc


def _sanitize_review_section(
    section: dict[str, Any], baseline: Any
) -> dict[str, Any]:
    """Narrow-only merge for ``[review]`` from a repository policy."""
    base = baseline if isinstance(baseline, dict) else {}
    safe: dict[str, Any] = {}
    # Never-enabled-by-default: the baseline is the operator's effective value.
    baseline_max = base.get("max_comments", 12)
    if not isinstance(baseline_max, int) or isinstance(baseline_max, bool) or baseline_max < 1:
        baseline_max = 12
    baseline_floor = base.get("severity_floor", "low")
    if baseline_floor not in _REVIEW_SEVERITY_RANK:
        baseline_floor = "low"
    baseline_block = base.get("block_on", "never")
    if baseline_block not in _REVIEW_BLOCK_RANK:
        baseline_block = "never"

    value = section.get("enabled")
    if value is False and base.get("enabled", True) is not False:
        safe["enabled"] = False

    value = section.get("max_comments")
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 1000:
        safe["max_comments"] = min(value, baseline_max)

    value = section.get("severity_floor")
    if isinstance(value, str) and value in _REVIEW_SEVERITY_RANK:
        floor = max(_REVIEW_SEVERITY_RANK[value], _REVIEW_SEVERITY_RANK[baseline_floor])
        safe["severity_floor"] = REVIEW_SEVERITIES[floor]

    value = section.get("block_on")
    if isinstance(value, str) and value in _REVIEW_BLOCK_RANK:
        # Lower rank is stricter; min() can only tighten or preserve.
        block = min(_REVIEW_BLOCK_RANK[value], _REVIEW_BLOCK_RANK[baseline_block])
        safe["block_on"] = (
            "never" if block == len(REVIEW_SEVERITIES) else REVIEW_SEVERITIES[block]
        )
    return safe


def sanitize_repo_policy(
    policy_data: dict[str, Any], baseline: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Rebuild a repo policy from :data:`REPO_POLICY_ALLOWED_KEYS`.

    A repo policy is advisory input, not a trusted config: anything outside the
    allowlist is dropped, odd shapes are skipped rather than raising, and the
    caller's ``policy_data`` is never mutated (a fresh dict is returned). When
    ``baseline`` is the operator's effective config, list values are intersected
    with it, so a repository can only narrow the operator's set.
    """
    safe: dict[str, Any] = {}
    if not isinstance(policy_data, dict):
        return safe
    for section_name, allowed_keys in REPO_POLICY_ALLOWED_KEYS.items():
        section = policy_data.get(section_name)
        if not isinstance(section, dict):
            continue
        if section_name == "review":
            baseline_section = (
                baseline.get("review") if isinstance(baseline, dict) else None
            )
            narrowed = _sanitize_review_section(section, baseline_section)
            if narrowed:
                safe["review"] = narrowed
            continue
        for key in allowed_keys:
            value = section.get(key)
            if key == "allowed_repair_categories":
                if not (isinstance(value, list) and all(isinstance(item, str) for item in value)):
                    continue
                if baseline is not None:
                    current = baseline.get(section_name)
                    current = current.get(key) if isinstance(current, dict) else None
                    allowed = current if isinstance(current, list) else []
                    value = [item for item in value if item in allowed]
                safe.setdefault(section_name, {})[key] = list(value)
            elif value is True:
                # ``False`` would relax an operator control, so it is ignored.
                safe.setdefault(section_name, {})[key] = True
    return safe


def apply_provider_section(config_dict: dict[str, Any], provider_section: Any) -> None:
    """Map the proposal's ``[provider]`` section onto the ``[llm]`` fields.

    The implementation has always called this section ``[llm]``. The proposal
    calls it ``[provider]``. Rather than keep two sources of truth, a
    configured ``[provider]`` section is translated into the ``[llm]``
    fields, and ``enabled = false`` forces the no-model provider so
    a disabled provider can never be reached.
    """
    if not isinstance(provider_section, dict) or not provider_section:
        return
    llm = config_dict.setdefault("llm", {})
    name = provider_section.get("name")
    if isinstance(name, str) and name.strip():
        llm["provider"] = name.strip()
    timeout = provider_section.get("request_timeout_seconds")
    if isinstance(timeout, int):
        llm["request_timeout_seconds"] = timeout
    max_chars = provider_section.get("max_context_chars")
    if isinstance(max_chars, int):
        llm["max_context_chars"] = max_chars
    consent = provider_section.get("send_repository_context")
    if isinstance(consent, bool):
        llm["data_sharing_consent"] = consent
    if not provider_section.get("enabled", False):
        # A disabled provider must not be contacted: fall back to the
        # no-model provider and withdraw the sharing consent. "none" is not
        # the deterministic test double: it refuses to produce output.
        llm["provider"] = "none"
        llm["data_sharing_consent"] = False


def load_config(
    repo_path: Path | None = None,
    config_file_override: Path | None = None,
    cli_overrides: dict[str, Any] | None = None,
    paths: AppPaths | None = None,
) -> tuple[AutoFixConfig, AppPaths]:
    active_paths = paths or get_default_paths()
    config_dict = AutoFixConfig().model_dump()

    # 1. User config file
    cfg_file = config_file_override or active_paths.config_file
    user_provider_section: Any = None
    if cfg_file and cfg_file.exists():
        user_cfg = load_toml_file(cfg_file)
        _deep_update(config_dict, user_cfg)
        user_provider_section = user_cfg.get("provider")

    # 1b. The proposal's [provider] section, when the operator configured one.
    # It is applied here so that environment variables and CLI overrides still
    # win over it.
    if user_provider_section is not None:
        apply_provider_section(config_dict, user_provider_section)

    # 2. Repository policy file (.autofix.toml or autofix-policy.toml)
    if repo_path and repo_path.is_dir():
        repo_policy_file = repo_path / ".autofix.toml"
        if not repo_policy_file.exists():
            repo_policy_file = repo_path / "autofix-policy.toml"
        if repo_policy_file.exists():
            repo_cfg = load_toml_file(repo_policy_file)
            safe_repo_cfg = sanitize_repo_policy(repo_cfg, baseline=config_dict)
            _deep_update(config_dict, safe_repo_cfg)

    # 3. Environment variables (e.g. AUTOFIX_POLICY_MODE=autofix, AUTOFIX_LLM_PROVIDER=openai)
    env_mode = os.environ.get("AUTOFIX_POLICY_MODE") or os.environ.get("AUTOFIX_MODE")
    if env_mode:
        config_dict.setdefault("policy", {})["mode"] = env_mode

    env_provider = os.environ.get("AUTOFIX_LLM_PROVIDER")
    if env_provider:
        config_dict.setdefault("llm", {})["provider"] = env_provider

    env_api_key = os.environ.get("AUTOFIX_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if env_api_key:
        config_dict.setdefault("llm", {})["api_key"] = env_api_key

    env_sandbox_runtime = os.environ.get("AUTOFIX_SANDBOX_RUNTIME")
    if env_sandbox_runtime:
        config_dict.setdefault("sandbox", {})["runtime"] = env_sandbox_runtime

    # 4. CLI overrides
    if cli_overrides:
        _deep_update(config_dict, cli_overrides)

    try:
        config = AutoFixConfig.model_validate(config_dict)
    except Exception as exc:
        raise ConfigurationError(f"Configuration validation failed: {exc}") from exc

    # Attach storage paths if not explicitly configured
    if config.storage.db_path is None:
        config.storage.db_path = active_paths.db_path
    if config.storage.artifacts_dir is None:
        config.storage.artifacts_dir = active_paths.artifacts_dir
    if config.storage.worktrees_dir is None:
        config.storage.worktrees_dir = active_paths.worktrees_dir

    return config, active_paths


def init_default_config_file(paths: AppPaths | None = None, overwrite: bool = False) -> Path:
    active_paths = paths or get_default_paths()
    active_paths.ensure_directories()

    target_file = active_paths.config_file
    if target_file.exists() and not overwrite:
        return target_file

    # The template must not drift from the validated matrix (see
    # docs/supported-matrix.md); imports stay local to avoid a config<->scanner cycle.
    from autofix_os.scanners.matrix import SUPPORTED_SCANNER_IDS

    matrix_scanners = ", ".join(f'"{scanner}"' for scanner in SUPPORTED_SCANNER_IDS)
    default_toml = f"""# CodeMend Default Configuration
[policy]
mode = "report" # "report" | "propose" | "autofix"
allowed_repair_categories = ["code_quality", "lint", "formatting", "type_error"]
risk_tier_allowlist = ["A"]
require_regression_test = true
forbid_protected_path_edits = true
failure_severity_threshold = "high"

[scanners]
# Phase 2 validated scanner matrix. Change this only to match what is actually
# installed; `autofix doctor` reports each scanner's availability.
enabled = [{matrix_scanners}]
optional = []
timeout_seconds = 300
max_output_bytes = 10000000

[resources]
wall_clock_timeout_seconds = 1800
max_attempts_per_finding = 3
max_changed_files_per_repair = 10
max_changed_lines_per_repair = 300
total_findings_cap = 20

[sandbox]
runtime = "docker" # "docker" | "process"
docker_image = "autofix-sandbox:scanner-tools"
deny_network = true
read_only_root = true

[llm]
# "none" means no model at all: only deterministic fixers can produce a
# repair. "mock" is the deterministic test double and stays an explicit
# opt-in, never the default.
provider = "none" # "none" | "mock" | "openai" | "anthropic" | "ollama"
model = "gpt-4o"
cost_ceiling_cents = 500.0
data_sharing_consent = false

[github]
enabled = true
use_gh_cli = true
default_draft_pr = true

[logging]
level = "INFO"
json_format = false
no_color = false
"""
    target_file.write_text(default_toml, encoding="utf-8")
    secure_file(target_file)
    return target_file
