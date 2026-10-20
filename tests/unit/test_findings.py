"""Unit tests for findings."""

from __future__ import annotations

from autofix_os.findings.fingerprint import compute_fingerprint, normalize_rule_family
from autofix_os.findings.lifecycle import can_transition, transition


def test_fingerprint_stable():
    a = compute_fingerprint("repo1", "RULE1", "src/a.py", 10, "Title")
    b = compute_fingerprint("repo1", "RULE1", "src/a.py", 10, "Title")
    assert a == b
    # severity/confidence not part of fingerprint
    assert len(a) == 64


def test_fingerprint_differs_by_location():
    a = compute_fingerprint("repo1", "RULE1", "src/a.py", 10, "Title")
    b = compute_fingerprint("repo1", "RULE1", "src/b.py", 10, "Title")
    assert a != b


def test_lifecycle_valid_transition():
    assert can_transition("discovered", "triaged") is True
    assert transition("discovered", "triaged") == "triaged"


def test_lifecycle_invalid_transition():
    assert can_transition("discovered", "verified") is False
    try:
        transition("discovered", "verified")
        raise AssertionError("should raise")
    except ValueError:
        pass


def test_false_positive_recorded():
    # false_positive reachable from diagnosing
    assert can_transition("diagnosing", "false_positive") is True


# --- Phase 2: rule-family normalization and fingerprint stability -------------


def test_rule_family_collapses_cross_scanner_aliases():
    """Equivalent rules from different tools must land in one family."""
    assert normalize_rule_family("bandit", "B105") == "secret.hardcoded-password"
    assert normalize_rule_family("ruff", "S105") == "secret.hardcoded-password"
    assert normalize_rule_family("bandit", "B301") == "deserialization.pickle"
    assert normalize_rule_family("ruff", "S301") == "deserialization.pickle"
    assert normalize_rule_family("bandit", "B602") == "execution.shell-true"
    assert normalize_rule_family("ruff", "S602") == "execution.shell-true"
    # The alias is keyed on the rule code *as the scanner reports it*: rule ids
    # are case-sensitive, so a lower-cased "b105" is a different (unknown) rule.
    assert normalize_rule_family("bandit", "b105") == "bandit.b105"
    assert normalize_rule_family("Bandit", "B105") == "secret.hardcoded-password"


def test_rule_family_keeps_unknown_rules_namespaced_by_scanner():
    """Two unrelated rules that share a code can never be merged by accident."""
    assert normalize_rule_family("ruff", "F401") == "ruff.f401"
    assert normalize_rule_family("mypy", "F401") == "mypy.f401"
    assert normalize_rule_family("ruff", "F401") != normalize_rule_family("mypy", "F401")


def test_rule_family_is_deterministic_and_slugged():
    first = normalize_rule_family("semgrep", "rules.python.lang.security.audit")
    second = normalize_rule_family("semgrep", "rules.python.lang.security.audit")
    assert first == second
    assert first.startswith("semgrep.")
    assert " " not in first and first == first.lower()


def test_rule_family_detects_secret_detector_families():
    problem = normalize_rule_family("detect-secrets", "DS_AWS", symbol="AWS Access Key")
    assert problem == "secret.aws-access-key"
    assert normalize_rule_family("secrets-regex", "SECRET_AWS_KEY") == "secret.aws-access-key"
    other = normalize_rule_family("detect-secrets", "DS_X", symbol="Some Other Detector")
    assert other == "secret.some-other-detector"


def test_rule_family_dependency_scanner_includes_package():
    family = normalize_rule_family("pip-audit", "CVE-2024-0001", symbol="requests")
    assert family == "dependency.requests.cve-2024-0001"


def test_fingerprint_excludes_unstable_absolute_paths_and_casing():
    """A re-scan on another machine must match: no absolute paths, no case drift."""
    relative = compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "Title")
    assert relative == compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "Title")
    # Windows separators are normalised to POSIX...
    assert relative == compute_fingerprint("repo1", "ruff.f401", "src\\a.py", 10, "Title")
    # ...title case and surrounding whitespace are ignored...
    assert relative == compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "  title  ")
    # ...and an absolute path is a different string, which is exactly why
    # adapters must relativise before calling this (see to_repo_relative).
    absolute = compute_fingerprint("repo1", "ruff.f401", "C:/repo/src/a.py", 10, "Title")
    assert absolute != relative


def test_fingerprint_normalises_dot_and_root_prefixes():
    """``./src/a.py``, ``/src/a.py`` and ``src/a.py`` are the same location.

    Fingerprints must be stable across machines and callers, so a leading ``./``
    or ``/`` is stripped before hashing. Adapters must still relativise absolute
    paths with ``to_repo_relative`` -- that is a separate guarantee, and it is
    what keeps a machine-specific prefix out of the hash in the first place.
    """
    plain = compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "Title")
    assert plain == compute_fingerprint("repo1", "ruff.f401", "./src/a.py", 10, "Title")
    assert plain == compute_fingerprint("repo1", "ruff.f401", "/src/a.py", 10, "Title")
    assert plain == compute_fingerprint("repo1", "ruff.f401", "  src/a.py  ", 10, "Title")


def test_fingerprint_changes_with_each_key_component():
    base = compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "Title")
    assert base != compute_fingerprint("repo2", "ruff.f401", "src/a.py", 10, "Title")
    assert base != compute_fingerprint("repo1", "ruff.f402", "src/a.py", 10, "Title")
    assert base != compute_fingerprint("repo1", "ruff.f401", "src/b.py", 10, "Title")
    assert base != compute_fingerprint("repo1", "ruff.f401", "src/a.py", 11, "Title")
    assert base != compute_fingerprint("repo1", "ruff.f401", "src/a.py", 10, "Other title")


def test_fingerprint_handles_missing_line_and_path():
    assert compute_fingerprint("repo1", "ruff.f401", None, None, "T") == compute_fingerprint(
        "repo1", "ruff.f401", "", 0, "T"
    )
    assert len(compute_fingerprint("repo1", "ruff.f401", None, None, None)) == 64
