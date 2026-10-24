"""Parser tests against trimmed samples captured from the live Phase 2 tools.

The samples under ``tests/fixtures/scanner_samples`` are cut down from real
captures of ruff 0.17.0, mypy 2.4.0, bandit 1.9.4, pip-audit 2.10.1 and
detect-secrets 1.5.0 (Phase 2 capture log). They are kept small and redacted:
the detect-secrets sample carries detector *hashes* never values, and the bandit
sample carries a clearly fake credential string.

Each test drives the adapter's parsing path through a mocked broker, so no real
tool is required. The final section runs the binaries actually installed on this
machine and ``pytest.skip``s with a clear reason when one is missing.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from autofix_os.findings.normalizer import normalize_findings
from autofix_os.scanners.bandit_adapter import BanditAdapter
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.scanners.detect_secrets_adapter import DetectSecretsAdapter
from autofix_os.scanners.mypy_adapter import MypyAdapter
from autofix_os.scanners.pip_audit_adapter import PipAuditAdapter
from autofix_os.scanners.ruff_adapter import RuffAdapter

SAMPLES = Path(__file__).resolve().parent.parent / "fixtures" / "scanner_samples"

#: Every committed sample must stay small enough to review in a diff.
MAX_SAMPLE_BYTES = 8 * 1024

FAKE_SECRET = "fixture-value-not-real"


def _sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def _broker_for(version_line: str, stdout: str, exit_code: int = 0):
    def broker(cmd, **kwargs):
        if "--version" in cmd:
            return ExecutionResult(0, version_line, "", False, 0.05, cmd)
        return ExecutionResult(exit_code, stdout, "", False, 0.2, cmd)

    return broker


def test_samples_exist_and_are_small():
    expected = {
        "ruff_check.json",
        "mypy_jsonl.json",
        "bandit_results.json",
        "pip_audit_dependencies.json",
        "detect_secrets_results.json",
    }
    present = {path.name for path in SAMPLES.glob("*")}
    assert expected <= present
    for path in SAMPLES.glob("*"):
        assert path.stat().st_size < MAX_SAMPLE_BYTES, f"{path.name} is too big to review"


# ------------------------------------------------------------------ #
# ruff -- JSON array
# ------------------------------------------------------------------ #
def test_ruff_real_sample_parsed(tmp_path: Path):
    adapter = RuffAdapter(broker=_broker_for("ruff 0.17.0", _sample("ruff_check.json"), exit_code=1))
    result = adapter.run(str(tmp_path), languages={"python": 1.0})
    assert result.status == "completed"
    assert result.exit_code == 1
    codes = [finding["rule_id"] for finding in result.findings]
    assert "I001" in codes

    i001 = next(finding for finding in result.findings if finding["rule_id"] == "I001")
    assert i001["category"] == "lint"
    assert i001["severity"] == "medium"
    assert i001["start_line"] == 1
    assert i001["end_line"] == 4
    # the sample carries an absolute filename; storage must be repo-relative POSIX
    assert i001["file_path"] == "insecure.py"
    assert "\\" not in str(i001["file_path"])
    # the locator (what fingerprints and reports derive from) is relative; the
    # raw tool payload legitimately stays verbatim as provenance evidence
    locator = i001["evidence"]["locator"]
    assert locator["path"] == "insecure.py"
    assert locator["line"] == 1
    assert "Users" not in json.dumps(i001["evidence"]["locator"])
    assert i001["remediation"] == "Organize imports"


# ------------------------------------------------------------------ #
# mypy -- JSON Lines
# ------------------------------------------------------------------ #
def test_mypy_real_sample_parsed(tmp_path: Path):
    adapter = MypyAdapter(broker=_broker_for("mypy 2.4.0", _sample("mypy_jsonl.json"), exit_code=1))
    result = adapter.run(str(tmp_path), languages={"python": 1.0})
    assert result.status == "completed"
    assert len(result.findings) == 3

    first = result.findings[0]
    assert first["rule_id"] == "return-value"
    assert first["severity"] == "high"
    assert first["file_path"] == "app/typed.py"  # backslash path normalized to POSIX
    assert first["start_line"] == 6
    assert first["end_column"] == 23

    warning = next(finding for finding in result.findings if finding["rule_id"] == "unused-ignore")
    assert warning["severity"] == "medium"

    multi_line = next(
        finding for finding in result.findings if finding["rule_id"] == "import-untyped"
    )
    assert multi_line["file_path"] == "app/insecure.py"
    assert multi_line["remediation"] and "types-PyYAML" in multi_line["remediation"]


# ------------------------------------------------------------------ #
# bandit -- results[]
# ------------------------------------------------------------------ #
def test_bandit_real_sample_parsed(tmp_path: Path):
    adapter = BanditAdapter(
        broker=_broker_for("bandit 1.9.4", _sample("bandit_results.json"), exit_code=1)
    )
    result = adapter.run(str(tmp_path), languages={"python": 1.0})
    assert result.status == "completed"
    assert len(result.findings) == 4

    by_rule = {finding["rule_id"]: finding for finding in result.findings}
    assert set(by_rule) == {"B403", "B105", "B324", "B602"}

    b105 = by_rule["B105"]
    assert b105["severity"] == "low"
    assert b105["confidence"] == "medium"
    assert b105["file_path"] == "app/settings.py"
    assert b105["start_line"] == 5
    assert b105["symbol"] == "hardcoded_password_string"
    assert b105["evidence"]["cwe"] == 259
    assert b105["evidence"]["raw"]["test_id"] == "B105"

    b324 = by_rule["B324"]
    assert b324["severity"] == "high"
    locator = b324["evidence"]["locator"]
    assert locator["path"] == "app/insecure.py"
    assert locator["line"] == 9


# ------------------------------------------------------------------ #
# pip-audit -- {"dependencies": [...]}
# ------------------------------------------------------------------ #
def test_pip_audit_real_sample_dedupes_repeated_advisory(tmp_path: Path):
    (tmp_path / "requirements.txt").write_text("pyyaml==5.3.1\n", encoding="utf-8")
    adapter = PipAuditAdapter(
        broker=_broker_for("pip-audit 2.10.1", _sample("pip_audit_dependencies.json"), exit_code=1)
    )
    result = adapter.run(str(tmp_path), languages={"python": 1.0})
    assert result.status == "completed"

    pyyaml = [finding for finding in result.findings if finding["symbol"] == "pyyaml"]
    # the tool reports PYSEC-2021-142 twice in this sample; it must appear once
    assert len(pyyaml) == 1
    finding = pyyaml[0]
    assert finding["rule_id"] == "PYSEC-2021-142"
    assert finding["severity"] == "high"  # CVE-2020-14343 alias present
    assert finding["evidence"]["severity_basis"] == "matrix:cve-alias"
    assert finding["evidence"]["fix_versions"] == ["5.4"]
    assert finding["file_path"] == "requirements.txt"

    # an advisory with no published CVE/GHSA alias degrades to the documented medium
    no_alias = next(finding for finding in result.findings if finding["symbol"] == "window-size")
    assert no_alias["severity"] == "medium"
    assert no_alias["evidence"]["severity_basis"] == "matrix:no-cve-alias"


# ------------------------------------------------------------------ #
# detect-secrets -- {"results": {path: [...]}}
# ------------------------------------------------------------------ #
def test_detect_secrets_real_sample_parsed(tmp_path: Path):
    adapter = DetectSecretsAdapter(
        broker=_broker_for("1.5.0", _sample("detect_secrets_results.json"), exit_code=0)
    )
    result = adapter.run(str(tmp_path))
    assert result.status == "completed"

    paths = sorted({finding["file_path"] for finding in result.findings})
    # tool-cache CACHEDIR.TAG hits are excluded; only real repo files remain
    assert paths == ["app/insecure.py", "app/settings.py"]

    rules = sorted({finding["rule_id"] for finding in result.findings})
    assert rules == ["DS_AWS_ACCESS_KEY", "DS_GITHUB_TOKEN", "DS_SECRET_KEYWORD"]

    verified = next(
        finding for finding in result.findings if finding["rule_id"] == "DS_AWS_ACCESS_KEY"
    )
    assert verified["confidence"] == "high"  # is_verified true
    assert verified["evidence"]["hashed_secret"] == "43ac72f576d973b3a7311a3a349e6e96811692ad"
    # evidence stores the detector's hash, never a plaintext credential
    assert "raw" not in verified["evidence"]


def test_detect_secrets_sample_carries_no_plaintext_secret():
    """No committed sample may contain a live credential."""
    text = _sample("detect_secrets_results.json")
    assert "AKIA" not in text
    assert "ghp_" not in text
    assert "-----BEGIN" not in text


# ------------------------------------------------------------------ #
# Live tools (skipped when the binary is absent)
# ------------------------------------------------------------------ #
def _python_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text(
        "import os\n"
        "import sys\n"
        "\n"
        "\n"
        f"PASSWORD = '{FAKE_SECRET}'\n"
        "\n"
        "\n"
        "def run() -> int:\n"
        "    return 'not an int'\n",
        encoding="utf-8",
    )
    return repo


@pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff binary not on PATH")
def test_live_ruff_reports_findings(tmp_path: Path):
    repo = _python_repo(tmp_path)
    result = RuffAdapter().run(str(repo), languages={"python": 1.0})
    assert result.status == "completed", result.error
    assert result.findings, "ruff found nothing in a file with unused imports"
    assert {finding["file_path"] for finding in result.findings} == {"app.py"}


@pytest.mark.skipif(shutil.which("mypy") is None, reason="mypy binary not on PATH")
def test_live_mypy_reports_a_type_error(tmp_path: Path):
    repo = _python_repo(tmp_path)
    result = MypyAdapter().run(str(repo), languages={"python": 1.0})
    assert result.status == "completed", result.error
    assert any(finding["category"] == "type_error" for finding in result.findings)


@pytest.mark.skipif(shutil.which("bandit") is None, reason="bandit binary not on PATH")
def test_live_bandit_reports_findings_on_python(tmp_path: Path):
    repo = _python_repo(tmp_path)
    result = BanditAdapter().run(str(repo), languages={"python": 1.0})
    assert result.status == "completed", result.error
    assert result.findings, "bandit found nothing in a file with a hardcoded credential"
    assert {finding["file_path"] for finding in result.findings} == {"app.py"}


@pytest.mark.skipif(shutil.which("bandit") is None, reason="bandit binary not on PATH")
def test_live_bandit_credential_never_lands_in_storage(tmp_path: Path):
    """The tool embeds the credential; the normalized, stored form must not.

    Bandit is the adversarial case: its ``issue_text`` and ``code`` carry the
    credential verbatim. The adapter contract keeps the raw tool item as
    provenance evidence, and ``normalize_finding`` is the seam that redacts it
    before it can reach a database, report or terminal.
    """
    repo = _python_repo(tmp_path)
    result = BanditAdapter().run(str(repo), languages={"python": 1.0})
    assert result.status == "completed", result.error
    b105 = [finding for finding in result.findings if finding["rule_id"] == "B105"]
    assert b105, "bandit did not report the hardcoded credential"

    # Pre-normalization the adapter holds the tool's own payload...
    assert FAKE_SECRET in json.dumps(b105[0]["evidence"]["raw"])

    # ...and normalization is what guarantees the secret never reaches storage.
    findings = normalize_findings(
        "repo", "run", "sha", "bandit", "1.9.4", [b105[0]], parser_version="phase2.scanner.v1"
    )
    stored = json.dumps(
        [
            {
                "title": f.title,
                "description": f.description,
                "symbol": f.symbol,
                "evidence": f.source_evidence,
                "payloads": [obs.payload for obs in f.sources],
                "excerpts": [obs.excerpt for obs in f.sources],
            }
            for f in findings
        ],
        default=str,
    )
    assert FAKE_SECRET not in stored
    assert "[REDACTED]" in stored


@pytest.mark.skipif(
    shutil.which("detect-secrets") is None, reason="detect-secrets binary not on PATH"
)
def test_live_detect_secrets_reports_hashes_only(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    key = "AKIAIOSFODNN7EXAMPLE"
    (repo / "settings.py").write_text(f"AWS_ACCESS_KEY_ID = '{key}'\n", encoding="utf-8")
    result = DetectSecretsAdapter().run(str(repo), timeout=180)
    assert result.status == "completed", result.error
    assert key not in json.dumps(result.findings)


class _RecordingBroker:
    """A broker that records the command the resolution container would run."""

    image = "autofix-sandbox:scanner-tools"

    def __init__(self) -> None:
        self.built: list[list[str]] = []
        self.wheelhouse: Path | None = None

    def runtime_ready(self) -> tuple[bool, str]:
        return (True, "ready")

    def build_docker_command(
        self,
        command: list[str],
        cwd: Path,
        env_overrides: dict[str, str],
        writable: bool = False,
        mounts: list[tuple[str, str, str]] | None = None,
        policy: Any = None,
        image: str | None = None,
    ) -> list[str]:
        self.built.append(list(command))
        for host_path, _container_path, _mode in mounts or []:
            self.wheelhouse = Path(host_path)
        return list(command)

    def run_captured(self, command: list[str], timeout: int = 0) -> tuple[int, str]:
        # The resolution is expected to leave a wheel behind for every pin.
        if self.wheelhouse is not None:
            (self.wheelhouse / "ruff-0.17.0-py3-none-any.whl").write_bytes(b"wheel")
        return (0, "")


def test_the_dependency_resolution_never_builds_a_package(tmp_path: Path) -> None:
    """Nothing that fetches a dependency may run a package's build backend.

    pip resolves a source distribution by PREPARING it, and preparing runs that
    package's build backend -- repository-controlled code. So the resolution
    only ever takes pre-built wheels, and it takes them inside the disposable
    container, not on the host.
    """
    from autofix_os.sandbox.prefetch import prefetch_dependencies

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("ruff==0.17.0" + chr(10), encoding="utf-8")

    broker = _RecordingBroker()
    prefetch_dependencies(
        repo,
        tmp_path / "wheelhouse",
        platform="manylinux_2_17_x86_64",
        python_version="3.11",
        broker=broker,
        network="enabled",
    )

    assert broker.built, "the resolver must have run"
    assert "--only-binary=:all:" in broker.built[0]
