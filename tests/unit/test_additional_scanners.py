"""Unit tests for additional scanner adapters.

Every adapter gates on capability before it does any work (see
``autofix_os.scanners.matrix.applicability_reason``), so a test that wants the
*parsing* path must declare the project languages the scanner needs. Passing
``languages=...`` explicitly is the honest way to do that: the gating is never
bypassed, it is given a project that actually applies.

``/fake/repo`` does not exist, so without an explicit language mix every adapter
correctly answers ``unsupported`` -- which is itself asserted here.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from autofix_os.scanners.bandit_adapter import BanditAdapter, BanditScanner
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.checkov_adapter import CheckovAdapter, CheckovScanner
from autofix_os.scanners.eslint_adapter import EslintAdapter, EslintScanner
from autofix_os.scanners.gitleaks_adapter import GitleaksAdapter, GitleaksScanner
from autofix_os.scanners.mypy_adapter import MypyAdapter, MypyScanner
from autofix_os.scanners.osv_adapter import OSVScannerAdapter, OsvScannerAdapter
from autofix_os.scanners.pyright_adapter import PyrightAdapter, PyrightScanner
from autofix_os.scanners.registry import default_scanners
from autofix_os.scanners.semgrep_adapter import SemgrepAdapter, SemgrepScanner
from autofix_os.scanners.trivy_adapter import TrivyAdapter, TrivyScanner
from autofix_os.scanners.tsc_adapter import TscAdapter, TscScanner

#: Project language mix used by the adapter tests. It contains at least one
#: language for every scanner under test, so gating stays in force and still
#: lets the parsing path run.
PYTHON = {"python": 1.0}
POLYGLOT = {"python": 1.0, "javascript": 0.5, "go": 0.25}


def _exec(
    cmd: list[str],
    *,
    exit_code: int = 0,
    stdout: str = "",
    stderr: str = "",
    timed_out: bool = False,
    duration: float = 0.1,
) -> ExecutionResult:
    return ExecutionResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        duration_seconds=duration,
        command=cmd,
    )


# ------------------------------------------------------------------ #
# BanditAdapter
# ------------------------------------------------------------------ #
def test_bandit_not_installed():
    broker = MagicMock(
        return_value=_exec([], exit_code=127, stderr="not found", duration=0.1)
    )
    adapter = BanditAdapter(broker=broker)
    assert adapter.is_available() is False
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "not_installed"
    assert res.findings == []
    # the frozen adapter reports the missing executable this way
    assert "executable not found" in (res.error or "")


def test_bandit_unsupported_without_python():
    """No declared Python mix and no real repo: capability gating answers first."""
    broker = MagicMock(return_value=_exec([], stdout="bandit 1.9.4"))
    adapter = BanditAdapter(broker=broker)
    res = adapter.run("/fake/repo")
    assert res.status == "unsupported"
    assert res.findings == []
    assert "unsupported" in (res.reason or "")
    # The scanner never ran, so it can never be mistaken for a clean result.
    assert res.is_clean is False


def test_bandit_completed_clean():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="bandit 1.9.4\n")
        return _exec(cmd, stdout=json.dumps({"results": []}), duration=0.2)

    adapter = BanditAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "completed"
    assert res.findings == []
    assert res.exit_code == 0
    assert res.command == adapter.scan_command()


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
            return _exec(cmd, stdout="bandit 1.9.4")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_bandit), duration=0.2)

    adapter = BanditAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "security"
    assert f["rule_id"] == "B101"
    assert f["severity"] == "low"
    assert f["confidence"] == "high"
    assert f["file_path"] == "app/main.py"
    assert f["start_line"] == 15
    locator = f["evidence"]["locator"]
    assert locator["path"] == "app/main.py"
    assert locator["line"] == 15
    assert f["evidence"]["raw"]["test_id"] == "B101"
    # raw output and command are always retained on a completed run
    assert res.raw_stdout
    assert res.parser_version


def test_bandit_timeout_and_error():
    def mock_broker_timeout(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="bandit 1.9.4")
        return _exec(cmd, exit_code=-1, timed_out=True, duration=5.0)

    adapter = BanditAdapter(broker=mock_broker_timeout)
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "timed_out"
    assert res.is_failure is True
    assert res.is_clean is False

    def mock_broker_crash(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="bandit 1.9.4")
        return _exec(cmd, exit_code=2, stderr="crash traceback", duration=0.2)

    adapter_crash = BanditAdapter(broker=mock_broker_crash)
    res_crash = adapter_crash.run("/fake/repo", languages=PYTHON)
    assert res_crash.status == "failed"
    assert "crash traceback" in (res_crash.error or "")


def test_bandit_malformed_output_fails():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="bandit 1.9.4")
        return _exec(cmd, stdout="not json at all", duration=0.2)

    adapter = BanditAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "failed"
    assert "unparsable" in (res.error or "")


# ------------------------------------------------------------------ #
# SemgrepAdapter
# ------------------------------------------------------------------ #
def test_semgrep_findings_parsed():
    sample_semgrep = {
        "results": [
            {
                "check_id": "rules.python.sqli",
                "path": "src/db.py",
                "start": {"line": 42, "col": 4},
                "end": {"line": 45, "col": 18},
                "extra": {
                    "message": "Possible SQL injection detected",
                    "severity": "ERROR",
                },
            }
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="1.20.0")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_semgrep), duration=0.3)

    adapter = SemgrepAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "security"
    assert f["rule_id"] == "rules.python.sqli"
    assert f["severity"] == "high"
    assert f["file_path"] == "src/db.py"
    assert f["start_line"] == 42
    assert f["end_line"] == 45
    locator = f["evidence"]["locator"]
    assert locator["path"] == "src/db.py"
    assert locator["line"] == 42
    assert f["evidence"]["severity_basis"] == "semgrep-severity"


def test_semgrep_unexpected_exit_fails():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="1.20.0")
        return _exec(cmd, exit_code=7, stderr="network unavailable", duration=0.3)

    adapter = SemgrepAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "failed"
    assert "network unavailable" in (res.error or "")


def test_semgrep_not_installed_uses_probe_command():
    broker = MagicMock(return_value=_exec([], exit_code=127, stderr="missing"))
    adapter = SemgrepAdapter(broker=broker)
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "not_installed"
    assert res.command == adapter.scan_command()


# ------------------------------------------------------------------ #
# MypyAdapter
# ------------------------------------------------------------------ #
def test_mypy_findings_parsed():
    mypy_output = (
        'src/main.py:10: error: Incompatible types in assignment (expression has type "int", variable has type "str")  [assignment]\n'
        'src/util.py:25: warning: Unused import "sys"  [unused-ignore]\n'
        "Found 1 error in 1 file (checked 2 source files)\n"
    )

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="mypy 2.4.0")
        return _exec(cmd, exit_code=1, stdout=mypy_output, duration=0.4)

    adapter = MypyAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "completed"
    assert len(res.findings) == 2
    f1 = res.findings[0]
    assert f1["category"] == "type_error"
    assert f1["rule_id"] == "assignment"
    assert f1["severity"] == "high"
    assert f1["file_path"] == "src/main.py"
    assert f1["start_line"] == 10
    locator = f1["evidence"]["locator"]
    assert locator["path"] == "src/main.py"
    assert locator["line"] == 10

    f2 = res.findings[1]
    assert f2["severity"] == "medium"
    assert f2["rule_id"] == "unused-ignore"


def test_mypy_unsupported_without_python():
    broker = MagicMock(return_value=_exec([], stdout="mypy 2.4.0"))
    adapter = MypyAdapter(broker=broker)
    res = adapter.run("/fake/repo")
    assert res.status == "unsupported"
    assert res.is_clean is False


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
            return _exec(cmd, stdout="pyright 1.1.320")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_pyright), duration=0.2)

    adapter = PyrightAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "type_error"
    assert f["rule_id"] == "reportGeneralTypeIssues"
    assert f["start_line"] == 20
    locator = f["evidence"]["locator"]
    assert locator["path"] == "src/server.py"
    assert locator["line"] == 20


def test_pyright_malformed_output_fails():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="pyright 1.1.320")
        return _exec(cmd, exit_code=1, stdout="<<not json>>", duration=0.2)

    adapter = PyrightAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=PYTHON)
    assert res.status == "failed"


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
            return _exec(cmd, stdout="osv-scanner version 1.4.0")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_osv), duration=0.5)

    adapter = OSVScannerAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "dependency"
    assert f["rule_id"] == "GHSA-j8r2-6x86-q33q"
    assert f["file_path"] == "poetry.lock"
    assert f["symbol"] == "requests"
    locator = f["evidence"]["locator"]
    assert locator["path"] == "poetry.lock"
    assert locator["line"] is None


def test_osv_legacy_shape_parsed():
    sample_osv = {
        "vulnerabilities": [
            {"id": "OSV-2020-111", "summary": "legacy shape", "details": "details"}
        ]
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="osv-scanner version 1.0.0")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_osv), duration=0.5)

    adapter = OsvScannerAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "completed"
    assert len(res.findings) == 1
    assert res.findings[0]["rule_id"] == "OSV-2020-111"
    assert res.findings[0]["file_path"] is None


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
            "Secret": "fixture-not-a-real-secret",
            "Match": "api_key = 'fixture-not-a-real-secret'",
            "Entropy": 4.2,
        }
    ]

    def mock_broker(cmd, **kwargs):
        if "version" in cmd:
            return _exec(cmd, stdout="v8.18.0\n")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_gitleaks), duration=0.2)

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
    locator = f["evidence"]["locator"]
    assert locator["path"] == "config/settings.py"
    assert locator["line"] == 12
    assert f["evidence"]["raw"]["Secret"] == "[REDACTED]"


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
                    "severity": "MEDIUM",
                }
            ]
        }
    }

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="2.4.0\n")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_checkov), duration=0.3)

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
    # A root-anchored checkov path ("/Dockerfile") names a file at the
    # repository root. ``to_repo_relative`` strips the leading slash so the
    # stored path (and therefore the fingerprint) is repository-relative and
    # identical on Windows and POSIX. The locator and the finding path agree.
    assert f["file_path"] == "Dockerfile"
    locator = f["evidence"]["locator"]
    assert locator["path"] == "Dockerfile"
    assert locator["line"] == 1


def test_checkov_list_of_blocks_parsed():
    blocks = [
        {"check_type": "dockerfile", "results": {"failed_checks": [
            {"check_id": "CKV_DOCKER_2", "check_name": "healthcheck", "file_path": "/Dockerfile",
             "file_line_range": [1, 1]}
        ]}},
        {"check_type": "terraform", "results": {"failed_checks": [
            {"check_id": "CKV_AWS_20", "check_name": "s3 acl", "file_path": "/main.tf",
             "file_line_range": [3, 5]}
        ]}},
    ]

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="2.4.0\n")
        return _exec(cmd, exit_code=1, stdout=json.dumps(blocks), duration=0.3)

    adapter = CheckovAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo")
    assert res.status == "completed"
    assert [f["rule_id"] for f in res.findings] == ["CKV_DOCKER_2", "CKV_AWS_20"]
    # Same relativisation contract as the single-block Checkov test above: a
    # root-anchored Checkov path ("/main.tf") names a file at the repository
    # root, and ``to_repo_relative`` strips the leading slash so the stored
    # path (and therefore the fingerprint) is identical on Windows and POSIX.
    assert res.findings[1]["file_path"] == "main.tf"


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
                        "PkgName": "left-pad",
                        "InstalledVersion": "1.0.0",
                        "FixedVersion": "1.0.1",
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
            return _exec(cmd, stdout="Version: 0.45.0\n")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample_trivy), duration=0.4)

    adapter = TrivyAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "completed"
    assert len(res.findings) == 2
    f1 = res.findings[0]
    assert f1["category"] == "dependency"
    assert f1["rule_id"] == "CVE-2023-1234"
    assert f1["severity"] == "critical"
    assert f1["symbol"] == "left-pad"
    locator = f1["evidence"]["locator"]
    assert locator["path"] == "package-lock.json"
    assert locator["line"] is None

    f2 = res.findings[1]
    assert f2["category"] == "iac"
    assert f2["rule_id"] == "AVD-DS-0002"
    assert f2["severity"] == "high"


def test_trivy_timeout():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="Version: 0.45.0\n")
        return _exec(cmd, exit_code=-1, timed_out=True, duration=5.0)

    adapter = TrivyAdapter(broker=mock_broker)
    res = adapter.run("/fake/repo", languages=POLYGLOT)
    assert res.status == "timed_out"
    assert res.is_failure is True


# ------------------------------------------------------------------ #
# EslintAdapter
# ------------------------------------------------------------------ #
ESLINT_SAMPLE = [
    {
        "filePath": "/repo/src/app.js",
        "messages": [
            {
                "ruleId": "no-unused-vars",
                "severity": 1,
                "message": "'unused' is assigned a value but never used.",
                "line": 1,
                "column": 7,
                "endLine": 1,
                "endColumn": 13,
            },
            {
                "ruleId": "no-eval",
                "severity": 2,
                "message": "eval can be harmful.",
                "line": 2,
                "column": 33,
                "endLine": 2,
                "endColumn": 37,
            },
        ],
        "errorCount": 1,
        "warningCount": 1,
    }
]


def test_eslint_findings_parsed(tmp_path):
    sample = json.loads(json.dumps(ESLINT_SAMPLE))
    sample[0]["filePath"] = str(tmp_path / "src" / "app.js")

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="v9.39.5\n")
        return _exec(cmd, exit_code=1, stdout=json.dumps(sample), duration=0.2)

    adapter = EslintAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run(str(tmp_path), languages={"javascript": 1.0})
    assert res.status == "completed"
    assert len(res.findings) == 2
    f1 = res.findings[0]
    assert f1["category"] == "lint"
    assert f1["rule_id"] == "no-unused-vars"
    assert f1["severity"] == "low"
    assert f1["start_line"] == 1
    f2 = res.findings[1]
    assert f2["rule_id"] == "no-eval"
    assert f2["severity"] == "medium"
    assert f2["file_path"] == "src/app.js"
    locator = f2["evidence"]["locator"]
    assert locator["path"] == "src/app.js"
    assert locator["line"] == 2


def test_eslint_never_loads_repository_config():
    adapter = EslintAdapter()
    command = adapter.scan_command()
    assert "--no-config-lookup" in command
    assert "--rule" in command
    assert "--format" in command
    assert "json" in command


def test_eslint_unsupported_without_javascript():
    broker = MagicMock(return_value=_exec([], stdout="v9.39.5"))
    adapter = EslintAdapter(broker=broker)
    res = adapter.run("/fake/repo")
    assert res.status == "unsupported"
    assert res.is_clean is False


def test_eslint_no_javascript_files_is_unsupported_not_clean():
    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="v9.39.5\n")
        return _exec(
            cmd,
            exit_code=2,
            stderr="You are linting \".\", but all of the files matching the glob pattern \".\" are ignored.",
        )

    adapter = EslintAdapter(broker=mock_broker)
    res = adapter.run("/repo", languages={"javascript": 1.0})
    assert res.status == "unsupported"
    assert res.is_clean is False


def test_eslint_clean_and_malformed():
    def mock_clean(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="v9.39.5\n")
        return _exec(cmd, stdout=json.dumps([{"filePath": "/repo/ok.js", "messages": []}]))

    adapter = EslintAdapter(broker=mock_clean)
    res = adapter.run("/repo", languages={"javascript": 1.0})
    assert res.status == "completed"
    assert res.findings == []

    def mock_broken(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="v9.39.5\n")
        return _exec(cmd, exit_code=1, stdout="<<not json>>")

    res_broken = EslintAdapter(broker=mock_broken).run("/repo", languages={"javascript": 1.0})
    assert res_broken.status == "failed"
    assert res_broken.is_clean is False


# ------------------------------------------------------------------ #
# TscAdapter
# ------------------------------------------------------------------ #
def test_tsc_findings_parsed(tmp_path):
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")
    tsc_output = (
        "app.ts(2,35): error TS2345: Argument of type 'string' is not assignable "
        "to parameter of type 'number'.\n"
    )

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="Version 5.9.3\n")
        return _exec(cmd, exit_code=2, stdout=tsc_output, duration=0.3)

    adapter = TscAdapter(broker=mock_broker)
    assert adapter.is_available() is True
    res = adapter.run(str(tmp_path), languages={"typescript": 1.0})
    assert res.status == "completed"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert f["category"] == "type_error"
    assert f["rule_id"] == "TS2345"
    assert f["severity"] == "high"
    assert f["file_path"] == "app.ts"
    assert f["start_line"] == 2
    assert f["evidence"]["locator"] == {"path": "app.ts", "line": 2}


def test_tsc_requires_tsconfig_and_language(tmp_path):
    broker = MagicMock(return_value=_exec([], stdout="Version 5.9.3"))
    adapter = TscAdapter(broker=broker)
    res = adapter.run(str(tmp_path), languages={"typescript": 1.0})
    assert res.status == "unsupported"
    assert "tsconfig.json" in (res.reason or "")
    res_lang = adapter.run(str(tmp_path))
    assert res_lang.status == "unsupported"


def test_tsc_error_without_diagnostics_is_not_clean(tmp_path):
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")

    def mock_broker(cmd, **kwargs):
        if "--version" in cmd:
            return _exec(cmd, stdout="Version 5.9.3\n")
        return _exec(cmd, exit_code=2, stderr="Cannot read file 'tsconfig.json'")

    res = TscAdapter(broker=mock_broker).run(str(tmp_path), languages={"typescript": 1.0})
    assert res.status == "failed"
    assert res.is_clean is False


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
    assert "pip-audit" in names
    assert "detect-secrets" in names
    assert "eslint" in names
    assert "tsc" in names
    # every registered adapter declares a spec whose id matches its name
    for scanner in scanners:
        assert scanner.spec.scanner_id == scanner.name


def test_scanner_aliases():
    assert BanditScanner is BanditAdapter
    assert SemgrepScanner is SemgrepAdapter
    assert MypyScanner is MypyAdapter
    assert PyrightScanner is PyrightAdapter
    assert OsvScannerAdapter is OSVScannerAdapter
    assert GitleaksScanner is GitleaksAdapter
    assert CheckovScanner is CheckovAdapter
    assert TrivyScanner is TrivyAdapter
    assert EslintScanner is EslintAdapter
    assert TscScanner is TscAdapter
