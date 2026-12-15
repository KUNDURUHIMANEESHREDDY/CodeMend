"""Capability gating and finding-identity tests for the Phase 2 scanner contract.

These tests pin the three behaviours the spec calls out explicitly and that are
easy to regress silently:

1. **unsupported is not a failure and not a clean result.** A Python-only scanner
   pointed at a repository with no Python sources must answer ``unsupported`` --
   never ``completed``, and never ``not_installed``. ``unsupported`` is also not
   in :data:`FAILURE_STATUSES`, but it still must not read as clean.
2. **Finding identity is stable and machine-independent.** Cross-scanner
   equivalences collapse (Bandit ``B105`` and Ruff ``S105`` are the same defect),
   unknown rules stay namespaced per scanner, and no absolute path can leak into
   a fingerprint.
3. **A secret never reaches storage in plaintext**, even when the upstream tool
   embeds it in its own message text.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autofix_os.findings.fingerprint import compute_fingerprint, normalize_rule_family
from autofix_os.findings.normalizer import normalize_findings
from autofix_os.scanners.adapter import (
    FAILURE_STATUSES,
    FINDING_CATEGORIES,
    NOT_RUN_STATUSES,
    ScannerResult,
    ScannerStatus,
    is_failure,
    normalize_confidence,
    normalize_severity,
    produced_result,
)
from autofix_os.scanners.bandit_adapter import BanditAdapter
from autofix_os.scanners.matrix import (
    EXPERIMENTAL_SCANNER_IDS,
    SUPPORTED_SCANNER_IDS,
    applicability_reason,
    matrix_entries,
)
from autofix_os.scanners.mypy_adapter import MypyAdapter
from autofix_os.scanners.pip_audit_adapter import PipAuditAdapter
from autofix_os.scanners.registry import (
    SCANNER_REGISTRY,
    canonical_scanner_id,
    default_scanners,
    select_scanners,
    spec_for,
)
from autofix_os.scanners.ruff_adapter import RuffAdapter

SECRET = "hunter2-secret"


# ------------------------------------------------------------------ #
# Status vocabulary
# ------------------------------------------------------------------ #
def test_status_vocabulary_is_closed_and_consistent():
    assert {status.value for status in ScannerStatus} == {
        "completed",
        "not_installed",
        "unsupported",
        "skipped",
        "timed_out",
        "failed",
    }
    # unsupported/skipped were not asked of, or not applicable to, anyone
    assert ScannerStatus.UNSUPPORTED.value not in FAILURE_STATUSES
    assert ScannerStatus.SKIPPED.value not in FAILURE_STATUSES
    # ...but they are still "did not run"
    assert ScannerStatus.UNSUPPORTED.value in NOT_RUN_STATUSES
    assert ScannerStatus.SKIPPED.value in NOT_RUN_STATUSES
    # the three real failures are reported as failures
    assert {ScannerStatus.NOT_INSTALLED.value, ScannerStatus.TIMED_OUT.value, ScannerStatus.FAILED.value} <= FAILURE_STATUSES


def test_produced_result_only_for_completed():
    assert produced_result("completed") is True
    for status in ("unsupported", "skipped", "not_installed", "timed_out", "failed"):
        assert produced_result(status) is False
        assert is_failure(status) is (status in FAILURE_STATUSES)


@pytest.mark.parametrize(
    "status, expect_failure",
    [
        ("completed", False),
        ("unsupported", False),
        ("skipped", False),
        ("not_installed", True),
        ("timed_out", True),
        ("failed", True),
    ],
)
def test_unfinished_statuses_are_never_clean(status, expect_failure):
    """Only ``completed`` with no findings may be described as clean."""
    result = ScannerResult(scanner_name="x", status=status, findings=[{"rule_id": "R"}])
    assert result.is_failure is expect_failure
    assert result.is_clean is False

    # an empty result is clean *only* because the tool actually ran
    empty = ScannerResult(scanner_name="x", status=status, findings=[])
    assert empty.is_clean is (status == "completed")


def test_empty_completed_result_is_clean_only_for_that_scanner():
    result = ScannerResult(scanner_name="x", status="completed", findings=[])
    assert result.is_clean is True
    assert produced_result(result.status) is True
    # a successful-empty result still ran and still carries no failure
    assert result.is_failure is False


# ------------------------------------------------------------------ #
# Capability gating
# ------------------------------------------------------------------ #
def test_python_scanner_unsupported_on_repo_without_python(tmp_path: Path):
    """A repo with only text/JS content is not a Python project."""
    (tmp_path / "README.md").write_text("# docs only\n", encoding="utf-8")
    (tmp_path / "app.js").write_text("console.log('hi')\n", encoding="utf-8")

    reason = applicability_reason(RuffAdapter.spec, tmp_path, None)
    assert reason is not None
    assert reason.startswith("unsupported")
    assert "python" in reason

    for adapter in (RuffAdapter(), MypyAdapter(), BanditAdapter()):
        result = adapter.run(str(tmp_path))
        assert result.status == ScannerStatus.UNSUPPORTED
        assert result.status != "completed"
        assert result.findings == []
        assert result.is_clean is False
        assert result.reason == result.error
        assert result.command  # the command that *would* have run is still recorded


def test_python_scanner_applicable_when_python_declared(tmp_path: Path):
    """An explicit language mix is honoured without touching the filesystem."""
    reason = applicability_reason(RuffAdapter.spec, tmp_path, {"python": 0.8, "javascript": 0.2})
    assert reason is None


def test_unrelated_language_mix_is_still_unsupported(tmp_path: Path):
    (tmp_path / "main.go").write_text("package main\n", encoding="utf-8")
    assert applicability_reason(MypyAdapter.spec, tmp_path, None) is not None
    assert applicability_reason(MypyAdapter.spec, tmp_path, {"go": 1.0}) is not None


def test_language_agnostic_scanner_always_applies(tmp_path: Path):
    from autofix_os.scanners.detect_secrets_adapter import DetectSecretsAdapter
    from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter

    for spec in (DetectSecretsAdapter.spec, GitleaksAdapter.spec):
        assert spec.languages == frozenset()
        assert applicability_reason(spec, tmp_path, None) is None
        assert applicability_reason(spec, tmp_path, {"go": 1.0}) is None


def test_manifest_requirement_gates_pip_audit(tmp_path: Path):
    """pip-audit additionally needs a requirements manifest to audit."""
    reason = applicability_reason(PipAuditAdapter.spec, tmp_path, {"python": 1.0})
    assert reason is not None
    assert "manifest" in reason

    (tmp_path / "requirements.txt").write_text("requests==2.19.0\n", encoding="utf-8")
    assert applicability_reason(PipAuditAdapter.spec, tmp_path, {"python": 1.0}) is None


# ------------------------------------------------------------------ #
# Support matrix
# ------------------------------------------------------------------ #
def test_matrix_declares_experimental_adapters_as_unsupported():
    entries = {entry.scanner_id: entry for entry in matrix_entries()}
    for scanner_id in SUPPORTED_SCANNER_IDS:
        assert entries[scanner_id].supported is True
        assert entries[scanner_id].executable
    for scanner_id in EXPERIMENTAL_SCANNER_IDS:
        assert entries[scanner_id].supported is False
        # experimental does not mean "missing": the adapter is registered
        assert scanner_id in SCANNER_REGISTRY


def test_every_registered_adapter_declares_a_matching_spec():
    for scanner_id, adapter_class in SCANNER_REGISTRY.items():
        spec = spec_for(scanner_id)
        assert spec is not None, scanner_id
        assert spec.scanner_id == scanner_id
        assert spec.category in FINDING_CATEGORIES
        assert adapter_class().spec.scanner_id == adapter_class().name


def test_network_requirement_is_declared_not_assumed():
    assert spec_for("trivy").requires_network is True
    assert spec_for("semgrep").requires_network is True
    assert spec_for("osv-scanner").requires_network is True
    assert spec_for("ruff").requires_network is False
    assert spec_for("bandit").requires_network is False


def test_aliases_resolve_and_unknown_ids_are_reported():
    assert canonical_scanner_id("osv") == "osv-scanner"
    assert canonical_scanner_id("detect_secrets") == "detect-secrets"
    adapters, unknown = select_scanners(["osv", "not-a-scanner"])
    assert [a.name for a in adapters] == ["osv-scanner"]
    assert unknown == ["not-a-scanner"]
    # no silent drop: every registered adapter is still constructible
    assert len(default_scanners()) == len(SCANNER_REGISTRY)


# ------------------------------------------------------------------ #
# Finding identity
# ------------------------------------------------------------------ #
def test_bandit_and_ruff_hardcoded_password_share_a_family():
    bandit_family = normalize_rule_family("bandit", "B105", "Possible hardcoded password")
    ruff_family = normalize_rule_family("ruff", "S105", "Possible hardcoded password")
    assert bandit_family == ruff_family == "secret.hardcoded-password"
    # the equivalence must survive fingerprinting too
    assert compute_fingerprint("repo", bandit_family, "app/s.py", 5, "pw") == compute_fingerprint(
        "repo", ruff_family, "app/s.py", 5, "pw"
    )


@pytest.mark.parametrize(
    "scanner,rule,expected",
    [
        ("bandit", "B301", "deserialization.pickle"),
        ("ruff", "S301", "deserialization.pickle"),
        ("bandit", "B324", "crypto.weak-hash"),
        ("ruff", "S324", "crypto.weak-hash"),
    ],
)
def test_other_cross_scanner_equivalences(scanner, rule, expected):
    assert normalize_rule_family(scanner, rule) == expected


def test_unknown_rules_stay_scanner_namespaced():
    assert normalize_rule_family("ruff", "F401") == "ruff.f401"
    assert normalize_rule_family("bandit", "B999") == "bandit.b999"
    # two scanners with the same unknown code never collapse by accident
    assert normalize_rule_family("ruff", "X1") != normalize_rule_family("bandit", "X1")


def test_fingerprint_is_stable_and_excludes_absolute_paths(tmp_path: Path):
    relative = "app/main.py"
    first = compute_fingerprint("repo-1", "python.b101", relative, 15, "Use of assert detected.")
    second = compute_fingerprint("repo-1", "python.b101", relative, 15, "Use of assert detected.")
    assert first == second
    assert len(first) == 64

    # Backslash paths are normalised, so a Windows-style repo-relative path and
    # its POSIX form are the same finding.
    assert compute_fingerprint("repo-1", "x", r"app\main.py", 15, "t") == compute_fingerprint(
        "repo-1", "x", "app/main.py", 15, "t"
    )
    # ...but the *input* path is hashed as given: an absolute prefix changes the
    # fingerprint, which is precisely why adapters must pass repo-relative paths
    # (normalize_finding does the relativisation before this is called).
    worktree_a = str(tmp_path / "a" / "app" / "main.py")
    worktree_b = str(tmp_path / "b" / "app" / "main.py")
    assert compute_fingerprint("repo-1", "x", worktree_a, 15, "t") != compute_fingerprint(
        "repo-1", "x", worktree_b, 15, "t"
    )
    assert compute_fingerprint("repo-1", "x", worktree_a, 15, "t") != compute_fingerprint(
        "repo-1", "x", "app/main.py", 15, "t"
    )

    # repository identity, line and title all participate
    base = compute_fingerprint("repo-1", "x", relative, 15, "t")
    assert base != compute_fingerprint("repo-2", "x", relative, 15, "t")
    assert base != compute_fingerprint("repo-1", "x", relative, 16, "t")
    assert base != compute_fingerprint("repo-1", "x", relative, 15, "other")

    # severity and confidence are excluded: a re-scan of unchanged code matches
    assert base == compute_fingerprint("repo-1", "x", relative, 15, "t")


def test_ruff_json_array_is_parsed_and_relativised(tmp_path: Path):
    """A ruff JSON array (real tool shape) yields one normalized finding."""
    payload = (
        '[{"cell": null, "code": "I001", "filename": "'
        + str(tmp_path / "app" / "insecure.py").replace("\\", "\\\\")
        + '", "location": {"row": 1, "column": 1},'
        ' "end_location": {"row": 4, "column": 12},'
        ' "message": "Import block is un-sorted or un-formatted",'
        ' "name": "unsorted-imports", "severity": "error",'
        ' "fix": {"message": "Organize imports"}}]'
    )
    # exercise the adapter's parsing indirectly through a completed run
    from autofix_os.scanners.broker import ExecutionResult

    def broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(0, "ruff 0.17.0", "", False, 0.05, cmd)
        return ExecutionResult(1, payload, "", False, 0.2, cmd)

    result = RuffAdapter(broker=broker).run(str(tmp_path), languages={"python": 1.0})
    assert result.status == "completed"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding["rule_id"] == "I001"
    assert finding["file_path"] == "app/insecure.py"
    assert "\\" not in str(finding["file_path"])
    # the *locator* is the field fingerprints and reports are built from, so it
    # must never carry the machine-specific absolute directory
    locator = finding["evidence"]["locator"]
    assert locator["path"] == "app/insecure.py"
    assert locator["line"] == 1
    assert str(tmp_path) not in str(finding["evidence"]["locator"])


# ------------------------------------------------------------------ #
# Secret redaction
# ------------------------------------------------------------------ #
def test_bandit_hardcoded_password_is_redacted_before_storage():
    """Bandit embeds the credential in issue_text; nothing plaintext may survive."""
    raw_finding = {
        "category": "security",
        "rule_id": "B105",
        "title": f'Possible hardcoded password: "{SECRET}"',
        "description": f'Possible hardcoded password: "{SECRET}" (bandit B105)',
        "severity": "low",
        "confidence": "medium",
        "file_path": "app/settings.py",
        "start_line": 6,
        "end_line": 6,
        "symbol": "hardcoded_password_string",
        "remediation": "Use a secret manager.",
        "evidence": {
            "locator": {"path": "app/settings.py", "line": 6},
            "raw": {
                "test_id": "B105",
                "issue_text": f"Possible hardcoded password: '{SECRET}'",
                "code": f'6 password = "{SECRET}"\n',
            },
        },
    }

    findings = normalize_findings(
        "repo", "run", "sha", "bandit", "1.9.4", [raw_finding], parser_version="phase2.scanner.v1"
    )
    assert len(findings) == 1
    finding = findings[0]

    stored_parts = [
        str(finding.title),
        str(finding.description),
        str(finding.symbol),
        str(finding.remediation),
        str(finding.source_evidence),
        str([obs.payload for obs in finding.sources]),
        str([obs.excerpt for obs in finding.sources]),
    ]
    for part in stored_parts:
        assert SECRET not in part, part
    assert "[REDACTED]" in str(finding.source_evidence)
    # the rule family still recognises the defect across scanners
    assert finding.rule_family == "secret.hardcoded-password"


def test_secrets_regex_adapter_never_stores_the_matched_value(tmp_path: Path):
    from autofix_os.scanners.secrets_adapter import SecretsAdapter

    (tmp_path / "settings.py").write_text(f'password = "{SECRET}"\n', encoding="utf-8")
    result = SecretsAdapter().run(str(tmp_path))
    assert result.status == "completed"
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding["rule_id"] == "SECRET_GENERIC_TOKEN"
    assert SECRET not in str(finding["evidence"])
    assert "[REDACTED]" in str(finding["evidence"]["redacted_line"])


# ------------------------------------------------------------------ #
# Severity / confidence normalization
# ------------------------------------------------------------------ #
@pytest.mark.parametrize(
    "reported,expected",
    [
        ("CRITICAL", "critical"),
        ("High", "high"),
        ("error", "high"),
        ("WARNING", "medium"),
        ("moderate", "medium"),
        ("minor", "low"),
        ("informational", "info"),
        (None, "medium"),
        ("nonsense", "medium"),
    ],
)
def test_normalize_severity_maps_scanner_vocabularies(reported, expected):
    assert normalize_severity(reported) == expected


@pytest.mark.parametrize(
    "reported,expected",
    [("HIGH", "high"), ("certain", "high"), ("Moderate", "medium"), ("low", "low"), (None, "medium")],
)
def test_normalize_confidence(reported, expected):
    assert normalize_confidence(reported) == expected
