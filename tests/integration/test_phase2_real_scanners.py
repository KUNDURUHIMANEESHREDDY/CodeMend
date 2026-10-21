"""Phase 2 acceptance test: the real scanner matrix, proved end to end.

This module is the executable form of the frozen Phase 2 contract. It runs the
**real, installed** external tools (ruff, mypy, bandit, pip-audit,
detect-secrets) through the real :class:`~autofix_os.application.scan_service.ScanService`
and the real CLI -- no scanner is mocked, stubbed or monkeypatched anywhere in
this file.

What it proves
--------------
===========  ==========================================================================
test         claim under test
===========  ==========================================================================
``seeded``   every seeded defect in ``phase2_python_app`` is found by the scanner that
             is supposed to find it (F401/B006, mypy ``return-value``, B105/B324/B602,
             B301, B506, the fake AWS key and GitHub token, and the PyYAML advisory).
``clean``    ``phase2_clean_python_app`` yields ``completed`` + zero findings + clean.
``unsupported``  a project with no Python sources reports ``unsupported`` (a gap) for the
             Python scanners -- never a silent clean.
``not_installed``  a missing executable is ``not_installed`` + exit 4, not clean.
``timed_out``  a scanner that exceeds its budget is ``timed_out`` + exit 4, not clean.
``invalid_config``  an unknown scanner id raises a configuration error (CLI exit 2), while
             the historical ``osv`` id resolves through the documented alias.
``evidence``  every finding's evidence reference resolves to a stored, checksummed artifact
             whose bytes hash to exactly that checksum -- and the fake AWS key never
             appears in stored text.
``rescan``   two scans of the same tree produce identical fingerprints.
``immutability``  a scan leaves the scanned tree byte-for-byte unchanged.
===========  ==========================================================================

Hermeticity
-----------
* ``AUTOFIX_DATA_DIR`` / ``AUTOFIX_CONFIG_DIR`` are redirected into ``tmp_path``.
* every scan runs against a **copy** of the committed fixture, never the fixture
  itself, so the repository tree is never mutated by a test.
* the database is a fresh SQLite file per test.

Skipping
--------
If any required binary is absent the whole module skips with the exact list of
missing tools -- the gate is never satisfied by pretending a scan happened.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from autofix_os.application.scan_service import ScanResult, ScanService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import ConfigurationError
from autofix_os.persistence.database import get_session
from autofix_os.scanners.matrix import MATRIX_ID, SUPPORTED_SCANNER_IDS

# ---------------------------------------------------------------------------
# Environment gate: prove the tools exist before claiming to test them.
# ---------------------------------------------------------------------------

REQUIRED_TOOLS: tuple[str, ...] = ("ruff", "mypy", "bandit", "pip-audit", "detect-secrets")

MISSING_TOOLS: list[str] = [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]

_wheelhouse = os.environ.get("AUTOFIX_WHEELHOUSE", "").strip()

#: The gate needs the network. pip-audit resolves the fixture's packages and
#: reads an advisory database; a wheelhouse makes the *packages* resolvable
#: offline, but the advisory lookup still needs the network, so a wheelhouse
#: on its own never made the gate runnable. It is an aid, not an enabler.
NETWORK_TESTS_ENABLED: bool = (
    os.environ.get("AUTOFIX_NETWORK_TESTS", "").strip() == "1"
)

#: When the gate is REQUIRED (CI declares it so), a gate that cannot run must
#: fail the run instead of skipping it: a skipped gate is a green run that
#: proved nothing. See tests/integration/test_phase2_gate_required.py.
PHASE2_REQUIRED: bool = os.environ.get("AUTOFIX_PHASE2_REQUIRED", "").strip() == "1"

_GATE_CAN_RUN: bool = not MISSING_TOOLS and NETWORK_TESTS_ENABLED

pytestmark = pytest.mark.skipif(
    not _GATE_CAN_RUN,
    reason=(
        (
            "Phase 2 acceptance requires the real scanner binaries; missing: "
            + (", ".join(MISSING_TOOLS) or "none")
            + ". Install with: pip install 'autofix-os[phase2]'."
        )
        if MISSING_TOOLS
        else (
            "The real scanner binaries are installed, but the Phase 2 acceptance"
            " gate needs network access (pip-audit resolves the fixture's packages"
            " and reads an advisory database). Set AUTOFIX_NETWORK_TESTS=1"
            + (
                "; AUTOFIX_WHEELHOUSE additionally makes the packages resolvable"
                " offline."
                if _wheelhouse
                else (
                    ". AUTOFIX_WHEELHOUSE can additionally make the packages"
                    " resolvable offline."
                )
            )
        )
    ),
)

HERE = Path(__file__).resolve()
FIXTURES = HERE.parent.parent / "fixtures"
SEEDED_FIXTURE = FIXTURES / "phase2_python_app"
CLEAN_FIXTURE = FIXTURES / "phase2_clean_python_app"
NON_PYTHON_FIXTURE = FIXTURES / "phase2_non_python_app"

REPO_ROOT = HERE.parent.parent.parent
SRC_DIR = REPO_ROOT / "src"

#: The deliberately-fake AWS key seeded in ``app/settings_fake.py``. Asserted to
#: be absent from stored evidence; never asserted to be present anywhere.
FAKE_AWS_KEY = "AKIAFAKEFAKEFAKEFAKE"

#: Tool caches that must never appear inside a scanned tree.
FORBIDDEN_SCAN_ARTIFACTS: tuple[str, ...] = (
    ".ruff_cache",
    ".mypy_cache",
    ".pytest_cache",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _copy_fixture(fixture: Path, tmp_path: Path) -> Path:
    """Copy a committed fixture into *tmp_path*; return the copy's root.

    Tests never scan the committed tree: any scanner that wrote into it would
    then be mutating the repository under test.
    """
    destination = tmp_path / fixture.name
    shutil.copytree(fixture, destination)
    return destination


def _snapshot(root: Path) -> dict[str, tuple[int, str]]:
    """Every file under *root* with its size and SHA-256."""
    snapshot: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            snapshot[path.relative_to(root).as_posix()] = (path.stat().st_size, digest)
    return snapshot


def _hermetic_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Point AutoFix state at throwaway directories. Returns (data, config)."""
    data_dir = tmp_path / "state"
    config_dir = tmp_path / "config"
    data_dir.mkdir(parents=True, exist_ok=True)
    config_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    return data_dir, config_dir


def _host_config() -> AutoFixConfig:
    """The configuration this acceptance gate runs with.

    This module proves the *host's* installed scanner matrix: the tools the
    operator installed, run through the real ScanService and the real CLI. The
    containerised matrix is a different gate -- the image must carry the tools
    -- and it lives in ``test_sandbox_container_real.py`` and
    ``test_sandbox_prove_real.py``.

    The runtime is therefore pinned to the host. Inside the container the image
    denies network, so ``pip-audit`` cannot reach its advisory database and the
    scan would be (correctly) "incomplete" -- which is not what this gate is
    about, and would make a passing matrix look like a failing one.
    """
    config = AutoFixConfig()
    config.sandbox.runtime = "process"
    return config

def _run_scan(
    tmp_path: Path,
    target: Path,
    *,
    config: AutoFixConfig | None = None,
    db_name: str = "scan.db",
) -> ScanResult:
    """Execute one real scan against *target* using an isolated database.

    Passing the same ``db_name`` for two scans replays the "re-scan the same
    repository" case, including repository-row reuse (which is what makes
    fingerprints comparable between runs).
    """
    active_config = config or _host_config()
    db_path = tmp_path / db_name
    artifacts_dir = tmp_path / "artifacts"
    service = ScanService(config=active_config, artifacts_dir=artifacts_dir)
    with get_session(db_path) as db:
        return service.execute_scan(db, target_path=target, mode="report")


def _scanner(result: ScanResult, scanner_id: str) -> dict[str, Any]:
    """The scanner document for *scanner_id* (fails loudly when absent)."""
    for document in result.scanners:
        if document.get("scanner_id") == scanner_id:
            return document
    raise AssertionError(f"scanner {scanner_id!r} is missing from the run document")


def _findings_for(result: ScanResult, scanner_id: str) -> list[dict[str, Any]]:
    return [finding for finding in result.findings if finding.get("source_scanner") == scanner_id]


def _rule_ids(findings: list[dict[str, Any]]) -> set[str]:
    return {str(finding.get("rule_id")) for finding in findings}


def _assert_untouched(before: dict[str, tuple[int, str]], root: Path) -> None:
    """The scanned tree is byte-for-byte identical and gained no tool caches."""
    after = _snapshot(root)
    assert after == before, (
        "scanning mutated the target tree: "
        f"added={sorted(set(after) - set(before))} "
        f"removed={sorted(set(before) - set(after))} "
        f"changed={sorted(k for k in set(before) & set(after) if before[k] != after[k])}"
    )
    for forbidden in FORBIDDEN_SCAN_ARTIFACTS:
        assert not (root / forbidden).exists(), f"scanner wrote {forbidden} into the scanned tree"


def _run_cli(
    args: list[str],
    *,
    tmp_path: Path,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the real CLI module in a subprocess with isolated AutoFix state."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)
    env["AUTOFIX_DATA_DIR"] = str(tmp_path / "cli-state")
    # The CLI must run the same matrix as the in-process gate: the host's
    # installed tools. The runtime is pinned for the same reason as in
    # ``_host_config`` -- the container denies network, so pip-audit could not
    # reach its advisory database there.
    config_dir = tmp_path / "cli-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_file = config_dir / "config.toml"
    if not config_file.exists():
        # Only when the caller did not write its own: a test that needs a
        # specific configuration (an unknown scanner id, for instance) owns it.
        config_file.write_text(
            '[sandbox]\nruntime = "process"\n', encoding="utf-8"
        )
    env["AUTOFIX_CONFIG_DIR"] = str(config_dir)
    env["NO_COLOR"] = "1"
    # Explicitly clear any developer-supplied cache override so the CLI is
    # tested with its own defaults.
    env.pop("MYPY_CACHE_DIR", None)
    return subprocess.run(
        [sys.executable, "-m", "autofix_os.cli.main", *args],
        cwd=str(cwd or REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )


# ---------------------------------------------------------------------------
# (a) Seeded detection: the real tools find the real seeds.
# ---------------------------------------------------------------------------


def test_real_matrix_detects_every_seeded_defect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every seeded defect is found by the scanner responsible for it."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    before = _snapshot(target)

    result = _run_scan(tmp_path, target)

    # The matrix itself.
    assert result.matrix_id == MATRIX_ID
    assert result.status == "completed"
    assert result.clean is False
    assert result.exit_code.value == 3, "a high finding must meet the default failure threshold"

    # Only `completed` means the tool ran; every matrix scanner must have run.
    for scanner_id in SUPPORTED_SCANNER_IDS:
        document = _scanner(result, scanner_id)
        assert document["status"] == "completed", f"{scanner_id}: {document['reason']}"
        if scanner_id == "pip-audit" and not NETWORK_TESTS_ENABLED:
            assert document["status"] == "skipped"
            continue
        assert document["findings_count"] > 0, f"{scanner_id} unexpectedly reported nothing"

    # ruff: F401 unused import and B006 mutable default.
    ruff_rules = _rule_ids(_findings_for(result, "ruff"))
    assert {"F401", "B006"} <= ruff_rules, f"ruff rules were {sorted(ruff_rules)}"

    # mypy: the annotated-function type error.
    mypy_findings = _findings_for(result, "mypy")
    assert "return-value" in _rule_ids(mypy_findings)
    typed_error = next(f for f in mypy_findings if f["rule_id"] == "return-value")
    assert typed_error["file_path"] == "app/typed.py"
    assert typed_error["severity"] == "high"

    # bandit: hardcoded password, weak hash, shell=True (plus B301/B506/import warns).
    bandit_rules = _rule_ids(_findings_for(result, "bandit"))
    assert {"B105", "B324", "B602", "B301", "B506"} <= bandit_rules, f"bandit rules were {sorted(bandit_rules)}"

    # detect-secrets: the fake AWS key file specifically.
    secret_findings = _findings_for(result, "detect-secrets")
    assert "DS_AWS_ACCESS_KEY" in _rule_ids(secret_findings)
    aws_finding = next(f for f in secret_findings if f["rule_id"] == "DS_AWS_ACCESS_KEY")
    assert aws_finding["file_path"] == "app/settings_fake.py"
    assert aws_finding["severity"] == "high"

    # pip-audit: names the PyYAML advisory and the pinned version.
    audit_findings = _findings_for(result, "pip-audit")
    assert audit_findings, "pip-audit reported no advisories for a known-vulnerable pin"
    assert any("PYSEC-2021-142" in str(f["rule_id"]) for f in audit_findings)
    assert "5.3.1" in " ".join(str(f["title"]) for f in audit_findings)

    _assert_untouched(before, target)


def test_real_cli_json_scan_reports_exit_code_three(tmp_path: Path) -> None:
    """The shipped CLI runs the same matrix and exits 3 for a high finding."""
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    completed = _run_cli(["--json", "scan", str(target)], tmp_path=tmp_path)

    assert completed.returncode == 3, completed.stderr[-2000:]
    document = json.loads(completed.stdout)
    assert document["exit_code"] == 3
    assert document["status"] == "completed"
    assert document["summary"]["findings_total"] > 0
    assert document["summary"]["clean"] is False
    assert set(document["summary"]["scanners_run"]) == set(SUPPORTED_SCANNER_IDS)
    rule_ids = {str(finding.get("rule_id")) for finding in document["findings"]}
    assert {"F401", "B006", "B105", "B324", "B602", "DS_AWS_ACCESS_KEY", "PYSEC-2021-142"} <= rule_ids


# ---------------------------------------------------------------------------
# (b) Clean is a positive result, not an absence of failure.
# ---------------------------------------------------------------------------


def test_clean_fixture_is_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A defect-free project yields exit 0, status completed and zero findings."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(CLEAN_FIXTURE, tmp_path)
    before = _snapshot(target)

    result = _run_scan(tmp_path, target)

    assert result.status == "completed"
    assert result.clean is True
    assert result.exit_code.value == 0
    assert result.findings_count == 0
    assert result.gaps == []
    assert result.scanners_not_run == []
    for scanner_id in SUPPORTED_SCANNER_IDS:
        document = _scanner(result, scanner_id)
        assert document["status"] == "completed", f"{scanner_id}: {document['reason']}"
        assert document["findings_count"] == 0

    _assert_untouched(before, target)


# ---------------------------------------------------------------------------
# (c) unsupported is a gap: neither clean nor a failure.
# ---------------------------------------------------------------------------


def test_non_python_project_reports_unsupported_not_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A project with no Python sources is reported as `unsupported`, never clean."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(NON_PYTHON_FIXTURE, tmp_path)
    before = _snapshot(target)

    result = _run_scan(tmp_path, target)

    # Capability gating: every Python scanner has nothing to analyse.
    for scanner_id in ("ruff", "mypy", "bandit", "pip-audit"):
        document = _scanner(result, scanner_id)
        assert document["status"] == "unsupported", f"{scanner_id} -> {document['status']}"
        assert document["reason"], f"{scanner_id} gave no reason for being unsupported"

    # Nothing may be reported as a failure: there was simply nothing to do.
    for document in result.scanners:
        assert document["status"] != "failed", document
        assert document["status"] not in ("not_installed", "timed_out"), document

    # The language-agnostic secret scanner still runs.
    assert _scanner(result, "detect-secrets")["status"] == "completed"

    # `unsupported` is a gap, and the run is incomplete -- not clean.
    assert result.findings_count == 0
    assert result.gaps, "an unsupported scanner must surface a gap"
    assert result.status == "incomplete"
    assert result.clean is False
    # Spec section 2.4 reserves exit 4 for required scanners that "failed,
    # timed out, or were unavailable" -- the ``not_installed``, ``timed_out``
    # and ``failed`` adapter states. ``unsupported`` means the tool is present
    # but not applicable to this project, which the adapter contract classifies
    # as a gap, not a failure. The run is therefore exit 0 while still being
    # reported as incomplete and not clean.
    assert result.exit_code.value == 0
    assert set(result.scanners_unsupported) >= {"ruff", "mypy", "bandit", "pip-audit"}

    _assert_untouched(before, target)


# ---------------------------------------------------------------------------
# (d) Unavailable is not clean.
# ---------------------------------------------------------------------------


def test_missing_executable_is_not_installed_and_exit_four(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A required scanner whose binary is missing fails the run with exit 4.

    The clean fixture is deliberate: it isolates scanner *unavailability* from a
    threshold violation, so exit 4 can only be caused by the missing binary. The
    precedence rule for the dirty case (exit 3 wins) is pinned separately by
    ``test_threshold_violation_precedes_missing_scanner``.
    """
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(CLEAN_FIXTURE, tmp_path)
    missing = tmp_path / "definitely-not-bandit" / "bandit"

    config = _host_config()
    config.scanners.tool_paths = {"bandit": str(missing)}
    result = _run_scan(tmp_path, target, config=config)

    bandit = _scanner(result, "bandit")
    assert bandit["status"] == "not_installed"
    assert bandit["findings_count"] == 0
    assert bandit["required"] is True

    # Nothing in this fixture breaches the threshold, so the non-zero exit code
    # is the missing scanner and nothing else.
    assert result.findings_count == 0
    assert result.clean is False
    assert result.exit_code.value == 4
    assert "bandit" in result.scanners_not_installed
    assert "bandit" in result.scanners_failed
    assert any("bandit" in gap for gap in result.gaps), result.gaps


def test_threshold_violation_precedes_missing_scanner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 3 wins when findings breach the threshold *and* a scanner is missing.

    Spec section 2.4 assigns both codes but defines no precedence between them.
    The decision recorded here: a threshold breach is an evidence-backed,
    actionable result, so it is reported as exit 3. The missing scanner is still
    surfaced honestly through ``status == "incomplete"``, ``clean is False`` and
    the ``gaps``/``scanners_not_installed`` fields.
    """
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    missing = tmp_path / "definitely-not-bandit" / "bandit"

    config = _host_config()
    config.scanners.tool_paths = {"bandit": str(missing)}
    result = _run_scan(tmp_path, target, config=config)

    assert _scanner(result, "bandit")["status"] == "not_installed"
    assert result.exit_code.value == 3
    assert result.status == "incomplete"
    assert result.clean is False
    assert "bandit" in result.scanners_not_installed
    assert any("bandit" in gap for gap in result.gaps), result.gaps


# ---------------------------------------------------------------------------
# (e) Timing out is distinct from failing and from clean.
# ---------------------------------------------------------------------------


def test_timed_out_scanner_is_distinct_and_exit_four(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A scanner that exceeds its budget is `timed_out`, never clean.

    The real Bandit binary is timed out by giving the run no time budget at all
    (``timeout_seconds = 0``), which the broker turns into a genuine
    ``subprocess.TimeoutExpired`` deterministically and without a fake tool.
    An earlier version of this test passed ``"<python> slow_script.py"`` as
    ``tool_paths["bandit"]``: that value is a single executable path, so the
    string was one nonexistent binary and the run reported ``not_installed``
    without ever reaching the timeout path.
    """
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)

    config = _host_config()
    config.scanners.enabled = ["bandit"]
    config.scanners.timeout_seconds = 0
    result = _run_scan(tmp_path, target, config=config)

    bandit = _scanner(result, "bandit")
    assert bandit["status"] == "timed_out", bandit
    assert bandit["findings_count"] == 0
    assert bandit["required"] is True

    assert result.clean is False
    assert result.exit_code.value == 4
    assert "bandit" in result.scanners_timed_out
    assert any("timeout" in gap.lower() or "timed out" in gap.lower() for gap in result.gaps), result.gaps


# ---------------------------------------------------------------------------
# (f) Invalid configuration is rejected; the historical alias still resolves.
# ---------------------------------------------------------------------------


def test_alias_resolves_and_unknown_scanner_id_is_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`osv` resolves to `osv-scanner`; a genuinely unknown id is a config error."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)

    # The historical `osv` id must not be treated as unknown any more.
    alias_config = _host_config()
    alias_config.scanners.enabled = ["osv"]
    alias_result = _run_scan(tmp_path, target, config=alias_config)
    osv = _scanner(alias_result, "osv-scanner")
    # osv-scanner is registered but not installed here: the point is that the id
    # resolved and the scanner ran (and was reported), instead of a config error.
    assert osv["status"] in ("not_installed", "completed", "failed", "unsupported"), osv

    # A truly unknown id is invalid configuration, not a silent no-op.
    bad_config = _host_config()
    bad_config.scanners.enabled = ["nope"]
    with pytest.raises(ConfigurationError) as excinfo:
        _run_scan(tmp_path, target, config=bad_config)
    assert "nope" in str(excinfo.value)
    assert "Unknown scanner id" in str(excinfo.value)


def test_cli_rejects_unknown_scanner_id_with_exit_two(tmp_path: Path) -> None:
    """The CLI maps an unknown scanner id to exit code 2 (invalid config)."""
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    config_dir = tmp_path / "cli-config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(
        '[scanners]\nenabled = ["nope"]\n',
        encoding="utf-8",
    )

    completed = _run_cli(["--json", "scan", str(target)], tmp_path=tmp_path)

    assert completed.returncode == 2, f"stdout={completed.stdout[-1500:]} stderr={completed.stderr[-1500:]}"


# ---------------------------------------------------------------------------
# (g) Every reported finding is backed by stored, verifiable evidence.
# ---------------------------------------------------------------------------


def test_findings_are_backed_by_stored_checksummed_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Evidence references resolve to artifacts whose bytes match their checksum."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)

    db_path = tmp_path / "evidence.db"
    service = ScanService(config=_host_config(), artifacts_dir=tmp_path / "artifacts")
    checked_artifact_ids: set[str] = set()
    checked_findings = 0

    with get_session(db_path) as db:
        result = service.execute_scan(db, target_path=target, mode="report")
        from autofix_os.db.models import Artifact

        assert result.findings, "expected findings to verify evidence against"
        for finding in result.findings:
            evidence = finding.get("evidence") or []
            assert evidence, f"finding {finding['rule_id']} has no evidence entry"
            for entry in evidence:
                artifact_id = entry.get("artifact_id")
                assert artifact_id, f"finding {finding['rule_id']} evidence has no artifact_id"
                artifact = db.get(Artifact, artifact_id)
                assert artifact is not None, f"artifact {artifact_id} is not in the database"
                path = Path(artifact.path)
                assert path.is_file(), f"artifact file {path} is missing"
                on_disk = hashlib.sha256(path.read_bytes()).hexdigest()
                assert on_disk == artifact.checksum_sha256, "stored file does not match its checksum"
                assert entry.get("artifact_checksum") == artifact.checksum_sha256, (
                    "evidence checksum does not match the artifact checksum"
                )
                assert artifact.artifact_type == f"scanner_raw_{entry['scanner']}"
                text = path.read_text(encoding="utf-8", errors="replace")
                assert FAKE_AWS_KEY not in text, (
                    f"the fake AWS key appears in the stored {artifact.artifact_type} artifact"
                )
                checked_artifact_ids.add(artifact_id)
            checked_findings += 1

    assert checked_findings == len(result.findings)
    assert checked_artifact_ids, "no evidence artifacts were checked"

    # The machine document must not leak the fake key either.
    assert FAKE_AWS_KEY not in json.dumps(result.to_dict())


def test_cli_findings_json_exposes_evidence_refs(tmp_path: Path) -> None:
    """`scan --json` -> `findings --json` exposes evidence refs that verify on disk."""
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    scan = _run_cli(["--json", "scan", str(target)], tmp_path=tmp_path)
    assert scan.returncode == 3, scan.stderr[-2000:]
    run_id = json.loads(scan.stdout)["run_id"]

    listed = _run_cli(["--json", "findings", run_id, "--evidence"], tmp_path=tmp_path)
    assert listed.returncode == 0, listed.stderr[-2000:]
    findings = json.loads(listed.stdout)
    assert isinstance(findings, list) and findings

    with_evidence = [f for f in findings if f.get("evidence")]
    assert with_evidence, "findings --evidence exposed no evidence references"
    for finding in with_evidence:
        for entry in finding["evidence"]:
            assert entry.get("artifact_id")
            assert entry.get("artifact_checksum")
            artifact_path = Path(entry["artifact_path"]) if entry.get("artifact_path") else None
            if artifact_path is not None:
                assert artifact_path.is_file()
                assert hashlib.sha256(artifact_path.read_bytes()).hexdigest() == entry["artifact_checksum"]


# ---------------------------------------------------------------------------
# (h) Rescan stability: identical seeds produce identical fingerprints.
# ---------------------------------------------------------------------------


def test_rescan_produces_identical_fingerprints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scanning the same tree twice yields the same fingerprints for the same seeds."""
    _hermetic_env(tmp_path, monkeypatch)
    target = _copy_fixture(SEEDED_FIXTURE, tmp_path)
    before = _snapshot(target)

    first = _run_scan(tmp_path, target)
    second = _run_scan(tmp_path, target)

    first_fingerprints = {str(f["fingerprint"]) for f in first.findings}
    second_fingerprints = {str(f["fingerprint"]) for f in second.findings}

    assert first_fingerprints == second_fingerprints
    assert first.findings_count == second.findings_count
    assert first.exit_code.value == second.exit_code.value == 3

    # Per-seed stability, so a regression cannot hide behind set equality.
    for scanner_id in SUPPORTED_SCANNER_IDS:
        first_rules = _rule_ids(_findings_for(first, scanner_id))
        second_rules = _rule_ids(_findings_for(second, scanner_id))
        assert first_rules == second_rules, f"{scanner_id} rule set drifted between runs"

    _assert_untouched(before, target)


# ---------------------------------------------------------------------------
# Immutability of the committed fixture tree itself.
# ---------------------------------------------------------------------------


def test_committed_fixture_carries_no_scanner_caches() -> None:
    """The committed fixtures must never contain tool caches or VCS state."""
    for fixture in (SEEDED_FIXTURE, CLEAN_FIXTURE, NON_PYTHON_FIXTURE):
        assert fixture.is_dir(), f"missing fixture: {fixture}"
        for forbidden in (*FORBIDDEN_SCAN_ARTIFACTS, ".git"):
            assert not (fixture / forbidden).exists(), f"{fixture.name} contains {forbidden}"
