"""Unit tests for scanner adapters."""

from __future__ import annotations

from autofix_os.scanners.fake_adapter import FakeScannerAdapter


def test_not_installed_distinguished():
    a = FakeScannerAdapter(name="x", available=False)
    r = a.run("/tmp")
    assert r.status == "not_installed"
    assert r.findings == []
    assert r.error is not None


def test_completed_no_findings():
    a = FakeScannerAdapter(name="x", available=True, findings=[])
    r = a.run("/tmp")
    assert r.status == "completed"
    assert r.findings == []
    assert r.error is None


def test_failed_distinguished():
    a = FakeScannerAdapter(name="x", available=True, fail=True)
    r = a.run("/tmp")
    assert r.status == "failed"
    assert r.error is not None


def test_findings_returned():
    findings = [{"rule_id": "R1", "title": "t", "severity": "high", "confidence": "high"}]
    a = FakeScannerAdapter(name="x", available=True, findings=findings)
    r = a.run("/tmp")
    assert r.status == "completed"
    assert len(r.findings) == 1
    assert r.findings[0]["rule_id"] == "R1"