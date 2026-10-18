"""Unit tests for additional scanner adapters."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from autofix_os.scanners.bandit_adapter import BanditAdapter, BanditScanner
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.checkov_adapter import CheckovAdapter, CheckovScanner
from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter, GitleaksScanner
from autofix_os.scanners.mypy_adapter import MypyAdapter, MypyScanner
from autofix_os.scanners.osv_adapter import OSVScannerAdapter, OsvScannerAdapter
from autofix_os.scanners.pyright_adapter import PyrightAdapter, PyrightScanner
from autofix_os.scanners.registry import default_scanners
from autofix_os.scanners.semgrep_adapter import SemgrepAdapter, SemgrepScanner
from autofix_os.scanners.trivy_adapter import TrivyAdapter, TrivyScanner


# ------------------------------------------------------------------ #
# BanditAdapter
# ------------------------------------------------------------------ #
def test_bandit_not_installed():
    broker = MagicMock(return_value=ExecutionResult(exit_code=127, stdout="", stderr="not found", timed_out=False, duration_seconds=0.1, command=[]))
    adapter = BanditAdapter(broker=broker)
    assert adapter.is_available() is False
    res = adapter.run("/fake/repo")
    assert res.status == "not_installed"
    assert res.findings == []
    assert "not installed" in (res.error or "")


def test_bandit_completed_clean():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="bandit 1.7.5\n", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=0, stdout=json.dumps({"results": []}), stderr="", timed_out=False, duration_seconds=0.2, command=cmd)

    adapter = BanditAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert res.findings == []


def test_bandit_findings_parsed():
    sample_bandit = {
        "results": [
            {
                "test_id": "B101",
                "issue_text": "Use of assert detected.",
                "issue_severity": "LOW",
                "issue_confidence": "HIGH",
                "filename": "app/main.py",
                "line_number": 15,
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="bandit 1.7.5", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_bandit), stderr="", timed_out=False, duration_seconds=0.2, command=cmd)

    adapter = BanditAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "security"
    assert f["rule_id"] == "B101"
    assert f["severity"] == "low"
    assert f["confidence"] == "high"
    assert f["file_path"] == "app/main.py"
    assert f["start_line"] == 15


def test_bandit_timeout_and_error():
    def mock_broker_timeout(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="bandit 1.7.5", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=-1, stdout="", stderr="", timed_out=True, duration_seconds=5.0, command=cmd)

    adapter = BanditAdapter(broker=mock_broker_timeout)
    res = adapter.run("/fake/repo")
    assert res.status == "timed_out"

    def mock_broker_crash(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="bandit 1.7.5", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=2, stdout="", stderr="crash traceback", timed_out=False, duration_seconds=0.2, command=cmd)

    adapter_crash = BanditAdapter(broker=mock_broker_crash)
    res_crash = adapter_crash.run("/fake/repo")
    assert res_crash.status == "failed"


# ------------------------------------------------------------------ #
# SemgrepAdapter
# ------------------------------------------------------------------ #
def test_semgrep_findings_parsed():
    sample_semgrep = {
        "results": [
            {
                "check_id": "rules.python.sqli",
                "path": "src/db.py",
                "start": {"line": 42},
                "end": {"line": 45},
                "extra": {
                    "message": "Possible SQL injection detected",
                    "severity": "ERROR",
                },
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="1.20.0", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_semgrep), stderr="", timed_out=False, duration_seconds=0.3, command=cmd)

    adapter = SemgrepAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["rule_id"] == "rules.python.sqli"
    assert f["severity"] == "high"
    assert f["file_path"] == "src/db.py"
    assert f["start_line"] == 42


# ------------------------------------------------------------------ #
# MypyAdapter
# ------------------------------------------------------------------ #
def test_mypy_findings_parsed():
    mypy_output = (
        "src/main.py:10: error: Incompatible types in assignment (expression has type \"int\", variable has type \"str\")  [assignment]\n"
        "src/util.py:25: warning: Unused import \"sys\"  [unused-ignore]\n"
        "Found 1 error in 1 file (checked 2 source files)\n"
    )

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="mypy 1.5.1", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=mypy_output, stderr="", timed_out=False, duration_seconds=0.4, command=cmd)

    adapter = MypyAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 2
    f1 = res.findings[0]
    assert f1["category"] == "type_error"
    assert f1["rule_id"] == "assignment"
    assert f1["severity"] == "high"
    assert f1["file_path"] == "src/main.py"
    assert f1["start_line"] == 10

    f2 = res.findings[1]
    assert f2["severity"] == "medium"
    assert f2["rule_id"] == "unused-ignore"


# ------------------------------------------------------------------ #
# PyrightAdapter
# ------------------------------------------------------------------ #
def test_pyright_findings_parsed():
    sample_pyright = {
        "generalDiagnostics": [
            {
                "file": "src/server.py",
                "severity": "error",
                "message": "Argument of type 'int' cannot be assigned to parameter of type 'str'",
                "rule": "reportGeneralTypeIssues",
                "range": {"start": {"line": 19}, "end": {"line": 19}},
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="pyright 1.1.320", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_pyright), stderr="", timed_out=False, duration_seconds=0.2, command=cmd)

    adapter = PyrightAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "type_error"
    assert f["rule_id"] == "reportGeneralTypeIssues"
    assert f["start_line"] == 20


# ------------------------------------------------------------------ #
# OSVScannerAdapter
# ------------------------------------------------------------------ #
def test_osv_scanner_findings_parsed():
    sample_osv = {
        "results": [
            {
                "source": {"path": "poetry.lock"},
                "packages": [
                    {
                        "package": {"name": "requests", "version": "2.19.0"},
                        "vulnerabilities": [
                            {
                                "id": "GHSA-j8r2-6x86-q33q",
                                "summary": "Unintended leak of Proxy-Authorization header in requests",
                                "details": "Vulnerability details here...",
                            }
                        ],
                    }
                ],
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="osv-scanner version 1.4.0", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_osv), stderr="", timed_out=False, duration_seconds=0.5, command=cmd)

    adapter = OSVScannerAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "dependency"
    assert f["rule_id"] == "GHSA-j8r2-6x86-q33q"
    assert f["file_path"] == "poetry.lock"


# ------------------------------------------------------------------ #
# GitleaksAdapter
# ------------------------------------------------------------------ #
def test_gitleaks_findings_parsed():
    sample_gitleaks = [
        {
            "RuleID": "generic-api-key",
            "Description": "Generic API Key detected",
            "File": "config/settings.py",
            "StartLine": 12,
            "EndLine": 12,
        }
    ]

    def mock_broker(cmd, **kwargs):
        if "version" in cmd:
            return ExecutionResult(exit_code=0, stdout="v8.18.0\n", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_gitleaks), stderr="", timed_out=False, duration_seconds=0.2, command=cmd)

    adapter = GitleaksAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "secret"
    assert f["rule_id"] == "generic-api-key"
    assert f["file_path"] == "config/settings.py"
    assert f["start_line"] == 12


# ------------------------------------------------------------------ #
# CheckovAdapter
# ------------------------------------------------------------------ #
def test_checkov_findings_parsed():
    sample_checkov = {
        "results": {
            "failed_checks": [
                {
                    "check_id": "CKV_DOCKER_2",
                    "check_name": "Ensure that HEALTHCHECK instructions have been added to container images",
                    "file_path": "/Dockerfile",
                    "file_line_range": [1, 10],
                }
            ]
        }
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="2.4.0\n", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_checkov), stderr="", timed_out=False, duration_seconds=0.3, command=cmd)

    adapter = CheckovAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "iac"
    assert f["rule_id"] == "CKV_DOCKER_2"
    assert f["start_line"] == 1
    assert f["end_line"] == 10


# ------------------------------------------------------------------ #
# TrivyAdapter
# ------------------------------------------------------------------ #
def test_trivy_findings_parsed():
    sample_trivy = {
        "Results": [
            {
                "Target": "package-lock.json",
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2023-1234",
                        "Severity": "CRITICAL",
                        "Title": "Remote code execution in package",
                    }
                ],
                "Misconfigurations": [
                    {
                        "ID": "AVD-DS-0002",
                        "Severity": "HIGH",
                        "Title": "Root user used in Dockerfile",
                    }
                ],
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(exit_code=0, stdout="Version: 0.45.0\n", stderr="", timed_out=False, duration_seconds=0.1, command=cmd)
        return ExecutionResult(exit_code=1, stdout=json.dumps(sample_trivy), stderr="", timed_out=False, duration_seconds=0.4, command=cmd)

    adapter = TrivyAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert len(res.findings) == 2
    f1 = res.findings[0]
    assert f1["category"] == "dependency"
    assert f1["rule_id"] == "CVE-2023-1234"
    assert f1["severity"] == "critical"

    f2 = res.findings[1]
    assert f2["category"] == "iac"
    assert f2["rule_id"] == "AVD-DS-0002"
    assert f2["severity"] == "high"


# ------------------------------------------------------------------ #
# Registry and Aliases
# ------------------------------------------------------------------ #
def test_default_scanners_registry():
    scanners = default_scanners()
    names = {s.name for s in scanners}
    assert "ruff" in names
    assert "secrets-regex" in names
    assert "bandit" in names
    assert "semgrep" in names
    assert "mypy" in names
    assert "pyright" in names
    assert "osv-scanner" in names
    assert "gitleaks" in names
    assert "checkov" in names
    assert "trivy" in names


def test_scanner_aliases():
    assert BanditScanner is BanditAdapter
    assert SemgrepScanner is SemgrepAdapter
    assert MypyScanner is MypyAdapter
    assert PyrightScanner is PyrightAdapter
    assert OsvScannerAdapter is OSVScannerAdapter
    assert GitleaksScanner is GitleaksAdapter
    assert CheckovScanner is CheckovAdapter
    assert TrivyScanner is TrivyAdapter
