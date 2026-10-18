"""Unit tests for findings."""

from __future__ import annotations

from autofix_os.findings.fingerprint import compute_fingerprint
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