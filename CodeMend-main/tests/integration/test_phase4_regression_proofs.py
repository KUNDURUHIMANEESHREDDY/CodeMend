"""Phase 4 Regression Proof Test Suite.

Proves:
1. Controlled known bug fixed and verified.
2. Deliberately bad patch rejected (multiple failure modes: test regression, unfixed vulnerability,
   diff policy violation, newly introduced secrets).
3. Required skipped or inconclusive checks prevent verified status (yields inconclusive or partially_verified,
   never verified).
4. Original working tree remains completely unchanged (immutability proof across clean, staged,
   unstaged, and untracked states for all repair outcomes).
5. Diagnosis false positive routing to needs_human_review.
6. End-to-end API integration for repair tasks, attempts, diffs, and verification reports.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.db.models import (
    PatchArtifact,
    RepairAttempt,
    RepairTask,
    Repository,
    VerificationCheck,
)
from autofix_os.db.session import get_session
from autofix_os.llm.llm import FakeLLMProvider
from autofix_os.main import app
from autofix_os.orchestration.repair_executor import execute_repair
from autofix_os.schemas.diagnosis import DiagnosisReport, FindingAssessment
from autofix_os.verification.gate import CheckResult, evaluate


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Helper to run git commands in a repository."""
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(autouse=True)
def _dev_auth(monkeypatch):
    """The legacy HTTP API is closed by default; these tests opt in explicitly.

    The trusted-local ``process`` runtime is declared here too: the repair
    executor refuses to run a repository test suite on the host unless the
    operator asked for it, and these proofs exercise that path deliberately.
    """
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNTIME", "process")


@pytest.fixture
def test_client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def fixture_repo(tmp_path: Path) -> Path:
    """Fixture that initializes a valid git repository with a known secret leak and unit test."""
    repo = tmp_path / "target_repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@autofix.test")
    _git(repo, "config", "user.name", "QA Engineer")
    _git(repo, "config", "core.autocrlf", "false")

    # Source file with known secret leak
    (repo / "auth.py").write_text('API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"\n', newline="\n")

    # Simple math utility with test
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", newline="\n")

    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "__init__.py").write_text("", newline="\n")
    (tests_dir / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        newline="\n",
    )
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'target-app'\nversion = '0.1.0'\n",
        newline="\n",
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "Initial commit with known secret and test")
    return repo


# ==============================================================================
# PROOF 1: Controlled Known Bug Fixed and Verified
# ==============================================================================


def test_controlled_known_bug_fixed_and_verified(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 1:

    Demonstrates that a controlled, reproducible bug is detected, repaired via a valid patch,
    verified through independent checks, and marked verified with complete audit and artifact trail.
    """
    # 1. Register repository
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    assert r_reg.status_code == 200, r_reg.text
    repo_id = r_reg.json()["id"]

    # 2. Run analysis scan
    r_scan = test_client.post(f"/repositories/{repo_id}/scans", json={})
    assert r_scan.status_code == 200, r_scan.text
    assert r_scan.json()["id"]

    # 3. Retrieve findings
    r_findings = test_client.get(f"/repositories/{repo_id}/findings")
    assert r_findings.status_code == 200
    findings = r_findings.json()
    assert len(findings) >= 1
    target_finding = next(f for f in findings if "auth.py" in (f.get("file_path") or ""))
    fid = target_finding["id"]
    assert target_finding["status"] == "discovered"

    # 4. Create repair task
    r_task = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    assert r_task.status_code == 202
    task_id = r_task.json()["id"]
    assert r_task.json()["status"] == "queued"

    # 5. Execute repair with a valid clean patch removing hardcoded secret
    good_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
"""
    r_exec = test_client.post(f"/repair-tasks/{task_id}/execute", json={"patch_diff": good_patch})
    assert r_exec.status_code == 200, r_exec.text
    result = r_exec.json()
    assert result["status"] == "verified"
    assert result["verification"] == "verified"
    assert "auth.py" in result["changed_files"]

    # 6. Verify database records and status updates
    db = get_session()
    try:
        # Finding updated to resolved-verified
        finding_row = db.query(FindingORM).filter(FindingORM.id == fid).first()
        assert finding_row is not None
        assert finding_row.status == "resolved-verified"

        # RepairTask updated to verified
        task_row = db.query(RepairTask).filter(RepairTask.id == task_id).first()
        assert task_row is not None
        assert task_row.status == "verified"
        assert task_row.outcome_reason == "verification=verified"

        # RepairAttempt recorded
        attempt_id = result["attempt_id"]
        attempt_row = db.query(RepairAttempt).filter(RepairAttempt.id == attempt_id).first()
        assert attempt_row is not None
        assert attempt_row.status == "verified"

        # Verification checks all passed
        checks = db.query(VerificationCheck).filter(VerificationCheck.repair_attempt_id == attempt_id).all()
        assert len(checks) >= 3  # unit_tests, secret_rescan, diff_policy
        for c in checks:
            assert c.status == "passed", f"Check {c.check_type} expected passed, got {c.status}"

        # PatchArtifact stored with valid content hash
        pa = db.query(PatchArtifact).filter(PatchArtifact.repair_attempt_id == attempt_id).first()
        assert pa is not None
        assert pa.status == "verified"
        assert pa.content_hash is not None
        assert len(pa.content_hash) == 64  # SHA-256
        assert Path(pa.diff_ref).exists()
        assert "API_KEY = None" in Path(pa.diff_ref).read_text(encoding="utf-8")
    finally:
        db.close()

    # 7. Verify via API endpoints
    r_attempts = test_client.get(f"/repair-tasks/{task_id}/attempts")
    assert r_attempts.status_code == 200
    assert len(r_attempts.json()) == 1
    assert r_attempts.json()[0]["status"] == "verified"

    r_diff = test_client.get(f"/repair-attempts/{attempt_id}/diff")
    assert r_diff.status_code == 200
    diff_data = r_diff.json()
    assert "API_KEY = None" in diff_data["diff"]
    assert "auth.py" in diff_data["changed_files"]

    r_verif = test_client.get(f"/repair-attempts/{attempt_id}/verification")
    assert r_verif.status_code == 200
    verif_checks = r_verif.json()
    assert isinstance(verif_checks, list)
    assert len(verif_checks) >= 3
    assert all(c["status"] == "passed" for c in verif_checks)


# ==============================================================================
# PROOF 2: Deliberately Bad Patch Rejected (Multiple Failure Modes)
# ==============================================================================


def test_deliberately_bad_patch_rejected_test_regression(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 2A:

    A patch that fixes the secret but breaks unit tests is strictly rejected.
    """
    # Register & scan
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    repo_id = r_reg.json()["id"]
    test_client.post(f"/repositories/{repo_id}/scans", json={})
    findings = test_client.get(f"/repositories/{repo_id}/findings").json()
    fid = findings[0]["id"]

    # Create task
    r_task = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    task_id = r_task.json()["id"]

    # Patch breaks calc.py unit test
    regressing_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a + b
+    return a - b
"""
    r_exec = test_client.post(f"/repair-tasks/{task_id}/execute", json={"patch_diff": regressing_patch})
    assert r_exec.status_code == 200
    res = r_exec.json()
    assert res["status"] == "rejected"
    assert res["verification"] == "rejected"

    # Verify task in DB is rejected and finding remains unresolved
    db = get_session()
    try:
        task_row = db.query(RepairTask).filter(RepairTask.id == task_id).first()
        assert task_row.status == "rejected"
        finding_row = db.query(FindingORM).filter(FindingORM.id == fid).first()
        assert finding_row.status != "resolved-verified"

        # Verification checks record failure on unit_tests
        aid = res["attempt_id"]
        checks = db.query(VerificationCheck).filter(VerificationCheck.repair_attempt_id == aid).all()
        test_check = next((c for c in checks if c.check_type == "unit_tests"), None)
        assert test_check is not None
        assert test_check.status == "failed"
    finally:
        db.close()


def test_deliberately_bad_patch_rejected_unfixed_vulnerability(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 2B:

    A patch that does not eliminate the defect is strictly rejected by scanner rescan.
    """
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    repo_id = r_reg.json()["id"]
    test_client.post(f"/repositories/{repo_id}/scans", json={})
    findings = test_client.get(f"/repositories/{repo_id}/findings").json()
    fid = findings[0]["id"]

    r_task = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    task_id = r_task.json()["id"]

    # Patch only modifies calc.py, leaving auth.py with the secret leak intact
    ineffective_patch = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,3 @@
 def add(a, b):
+    # comment
     return a + b
"""
    r_exec = test_client.post(f"/repair-tasks/{task_id}/execute", json={"patch_diff": ineffective_patch})
    assert r_exec.status_code == 200
    res = r_exec.json()
    assert res["status"] == "rejected"
    assert res["verification"] == "rejected"

    db = get_session()
    try:
        aid = res["attempt_id"]
        checks = db.query(VerificationCheck).filter(VerificationCheck.repair_attempt_id == aid).all()
        sec_check = next((c for c in checks if c.check_type == "secret_rescan"), None)
        assert sec_check is not None
        assert sec_check.status == "failed"
    finally:
        db.close()


def test_deliberately_bad_patch_rejected_diff_policy_violation(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 2C:

    A patch that touches disallowed files (e.g. .env, .github/workflows) is rejected immediately.
    """
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    repo_id = r_reg.json()["id"]
    test_client.post(f"/repositories/{repo_id}/scans", json={})
    findings = test_client.get(f"/repositories/{repo_id}/findings").json()
    fid = findings[0]["id"]

    r_task = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    task_id = r_task.json()["id"]

    # Disallowed file touched
    disallowed_patch = """--- a/.env
+++ b/.env
@@ -1 +1 @@
-PORT=3000
+PORT=8000
"""
    r_exec = test_client.post(f"/repair-tasks/{task_id}/execute", json={"patch_diff": disallowed_patch})
    assert r_exec.status_code == 200
    res = r_exec.json()
    assert res["status"] == "rejected"
    assert "disallowed file path" in res["reason"].lower()


def test_deliberately_bad_patch_rejected_introduces_new_secret(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 2D:

    A patch that introduces a new secret token is rejected by secret rescan.
    """
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    repo_id = r_reg.json()["id"]
    test_client.post(f"/repositories/{repo_id}/scans", json={})
    findings = test_client.get(f"/repositories/{repo_id}/findings").json()
    fid = findings[0]["id"]

    r_task = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    task_id = r_task.json()["id"]

    # Replaces key with a brand new live token
    new_secret_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = "sk-99999999999999999999999999999999"
"""
    r_exec = test_client.post(f"/repair-tasks/{task_id}/execute", json={"patch_diff": new_secret_patch})
    assert r_exec.status_code == 200
    res = r_exec.json()
    assert res["status"] == "rejected"
    assert res["verification"] == "rejected"


# ==============================================================================
# PROOF 3: Required Skipped / Inconclusive Checks Prevent Verified Status
# ==============================================================================


def test_gate_evaluator_strict_logic():
    """Unit proof for the verification gate evaluator matrix."""
    # 1. All required passed -> verified
    c1 = [
        CheckResult(check_type="tests", command=None, status="passed", required=True),
        CheckResult(check_type="secrets", command=None, status="passed", required=True),
    ]
    assert evaluate(c1) == "verified"

    # 2. Any required failed -> rejected
    c2 = [
        CheckResult(check_type="tests", command=None, status="failed", required=True),
        CheckResult(check_type="secrets", command=None, status="passed", required=True),
    ]
    assert evaluate(c2) == "rejected"

    # 3. Any required skipped -> inconclusive (NEVER verified)
    c3 = [
        CheckResult(check_type="tests", command=None, status="skipped", required=True),
        CheckResult(check_type="secrets", command=None, status="passed", required=True),
    ]
    assert evaluate(c3) == "inconclusive"

    # 4. Any required inconclusive -> inconclusive (NEVER verified)
    c4 = [
        CheckResult(check_type="tests", command=None, status="inconclusive", required=True),
        CheckResult(check_type="secrets", command=None, status="passed", required=True),
    ]
    assert evaluate(c4) == "inconclusive"

    # 5. Required passed, but non-required skipped -> partially_verified
    c5 = [
        CheckResult(check_type="tests", command=None, status="passed", required=True),
        CheckResult(check_type="linter", command=None, status="skipped", required=False),
    ]
    assert evaluate(c5) == "partially_verified"

    # 6. Required passed, but non-required inconclusive -> partially_verified
    c6 = [
        CheckResult(check_type="tests", command=None, status="passed", required=True),
        CheckResult(check_type="linter", command=None, status="inconclusive", required=False),
    ]
    assert evaluate(c6) == "partially_verified"

    # 7. Empty checks list
    assert evaluate([]) == "inconclusive"


def test_required_skipped_check_prevents_verified_in_executor(fixture_repo: Path):
    """Integration Proof 3A:

    When a required check is skipped, the repair executor transitions to 'unresolved',
    never 'verified', and the finding remains unresolved.
    """
    db = get_session()
    try:
        # Create test DB records
        repo_row = Repository(
            provider="local",
            display_name="test_repo",
            canonical_location=str(fixture_repo),
            status="active",
        )
        db.add(repo_row)
        db.commit()

        finding_row = FindingORM(
            repository_id=repo_row.id,
            fingerprint="fp-test-skipped",
            category="security",
            rule_id="SECRET-TEST",
            title="Secret Leak",
            severity="high",
            confidence="high",
            status="in-repair",
            source_scanner="secrets-regex",
        )
        db.add(finding_row)
        db.commit()

        task_row = RepairTask(
            finding_id=finding_row.id,
            base_commit_sha="",
            status="queued",
            current_stage="queued",
        )
        db.add(task_row)
        db.commit()

        good_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
"""
        # Inject an extra required check that was skipped (e.g. missing external tool/runner)
        extra_skipped_check = CheckResult(
            check_type="external_integration_tests",
            command="run-e2e",
            status="skipped",
            required=True,
        )

        res = execute_repair(
            db=db,
            task_id=task_row.id,
            patch_diff=good_patch,
            extra_checks=[extra_skipped_check],
        )

        # Status must be unresolved, verification must be inconclusive, NOT verified
        assert res["status"] == "unresolved"
        assert res["verification"] == "inconclusive"

        db.refresh(task_row)
        db.refresh(finding_row)
        assert task_row.status == "unresolved"
        assert finding_row.status != "resolved-verified"
    finally:
        db.close()


def test_non_required_inconclusive_check_yields_partially_verified(fixture_repo: Path):
    """Integration Proof 3B:

    When all required checks pass but a non-required check is inconclusive,
    the verification report yields 'partially_verified' and the task does NOT become 'verified'.
    """
    db = get_session()
    try:
        repo_row = Repository(
            provider="local",
            display_name="test_repo_partially",
            canonical_location=str(fixture_repo),
            status="active",
        )
        db.add(repo_row)
        db.commit()

        finding_row = FindingORM(
            repository_id=repo_row.id,
            fingerprint="fp-test-partially",
            category="security",
            rule_id="SECRET-TEST",
            title="Secret Leak",
            severity="high",
            confidence="high",
            status="in-repair",
            source_scanner="secrets-regex",
        )
        db.add(finding_row)
        db.commit()

        task_row = RepairTask(
            finding_id=finding_row.id,
            base_commit_sha="",
            status="queued",
            current_stage="queued",
        )
        db.add(task_row)
        db.commit()

        good_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
"""
        # Non-required check inconclusive
        extra_optional_check = CheckResult(
            check_type="optional_flaky_benchmark",
            command="bench",
            status="inconclusive",
            required=False,
        )

        res = execute_repair(
            db=db,
            task_id=task_row.id,
            patch_diff=good_patch,
            extra_checks=[extra_optional_check],
        )

        assert res["status"] == "unresolved"
        assert res["verification"] == "partially_verified"

        db.refresh(task_row)
        db.refresh(finding_row)
        assert task_row.status == "unresolved"
        assert finding_row.status != "resolved-verified"
    finally:
        db.close()


# ==============================================================================
# PROOF 4: Original Working Tree Immutability Proof
# ==============================================================================


def test_original_working_tree_immutability(test_client: TestClient, fixture_repo: Path):
    """Regression Proof 4:

    Rigorous proof that the user's original repository working tree remains 100% UNCHANGED
    after repair attempts (including uncommitted dirty edits, staged changes, and untracked files).
    Tested across verified repairs, rejected repairs, diff policy violations, and malformed diffs.
    """
    # 1. Dirty the original working tree with uncommitted states:
    # A. Unstaged modification
    (fixture_repo / "calc.py").write_text("def add(a, b):\n    # user unstaged WIP\n    return a + b\n")

    # B. Staged modification
    (fixture_repo / "staged_file.py").write_text("# user staged change\n")
    _git(fixture_repo, "add", "staged_file.py")

    # C. Untracked file
    untracked_content = "important developer scratchpad notes - do not erase!"
    (fixture_repo / "scratchpad.txt").write_text(untracked_content)

    # 2. Record full pre-repair repository state
    pre_status = _git(fixture_repo, "status", "--porcelain").stdout
    pre_diff_unstaged = _git(fixture_repo, "diff").stdout
    pre_diff_staged = _git(fixture_repo, "diff", "--staged").stdout
    pre_head = _git(fixture_repo, "rev-parse", "HEAD").stdout.strip()
    pre_branch = _git(fixture_repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    pre_worktrees = _git(fixture_repo, "worktree", "list").stdout

    # Verify our pre-condition has dirty states
    assert "calc.py" in pre_status
    assert "staged_file.py" in pre_status
    assert "scratchpad.txt" in pre_status

    # Register & scan
    r_reg = test_client.post("/repositories/local", json={"path": str(fixture_repo)})
    repo_id = r_reg.json()["id"]
    test_client.post(f"/repositories/{repo_id}/scans", json={})
    findings = test_client.get(f"/repositories/{repo_id}/findings").json()
    target_finding = next(f for f in findings if f.get("source_scanner") == "secrets-regex" and "auth.py" in (f.get("file_path") or ""))
    fid = target_finding["id"]

    # Helper function to assert repository immutability
    def assert_repo_immutability(stage_name: str):
        post_status = _git(fixture_repo, "status", "--porcelain").stdout
        post_diff_unstaged = _git(fixture_repo, "diff").stdout
        post_diff_staged = _git(fixture_repo, "diff", "--staged").stdout
        post_head = _git(fixture_repo, "rev-parse", "HEAD").stdout.strip()
        post_branch = _git(fixture_repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        post_worktrees = _git(fixture_repo, "worktree", "list").stdout

        assert post_status == pre_status, f"[{stage_name}] git status modified!"
        assert post_diff_unstaged == pre_diff_unstaged, f"[{stage_name}] unstaged diff changed!"
        assert post_diff_staged == pre_diff_staged, f"[{stage_name}] staged diff changed!"
        assert post_head == pre_head, f"[{stage_name}] HEAD SHA changed!"
        assert post_branch == pre_branch, f"[{stage_name}] active branch changed!"
        assert post_worktrees == pre_worktrees, f"[{stage_name}] orphaned worktrees detected!"
        assert (fixture_repo / "scratchpad.txt").read_text() == untracked_content
        assert (fixture_repo / "auth.py").read_text() == 'API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"\n'

    # --- Scenario 4A: After successful verified repair ---
    r_task_1 = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    tid_1 = r_task_1.json()["id"]
    good_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
"""
    r_exec_1 = test_client.post(f"/repair-tasks/{tid_1}/execute", json={"patch_diff": good_patch})
    assert r_exec_1.status_code == 200
    assert r_exec_1.json()["status"] == "verified"
    assert_repo_immutability("after_verified_repair")

    # --- Scenario 4B: After rejected repair (bad patch) ---
    r_task_2 = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    tid_2 = r_task_2.json()["id"]
    bad_patch = """--- a/auth.py
+++ b/auth.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = "sk-badbadbadbadbadbadbadbadbadbad12"
"""
    r_exec_2 = test_client.post(f"/repair-tasks/{tid_2}/execute", json={"patch_diff": bad_patch})
    assert r_exec_2.status_code == 200
    assert r_exec_2.json()["status"] == "rejected"
    assert_repo_immutability("after_rejected_repair")

    # --- Scenario 4C: After diff policy rejection ---
    r_task_3 = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    tid_3 = r_task_3.json()["id"]
    policy_patch = """--- a/.env
+++ b/.env
@@ -1 +1 @@
-X=1
+X=2
"""
    r_exec_3 = test_client.post(f"/repair-tasks/{tid_3}/execute", json={"patch_diff": policy_patch})
    assert r_exec_3.status_code == 200
    assert r_exec_3.json()["status"] == "rejected"
    assert_repo_immutability("after_policy_violation")

    # --- Scenario 4D: After malformed patch syntax (patch apply failure) ---
    r_task_4 = test_client.post(f"/findings/{fid}/repair-tasks", json={})
    tid_4 = r_task_4.json()["id"]
    malformed_patch = "GARBAGE NOT A UNIFIED DIFF @@ broken"
    r_exec_4 = test_client.post(f"/repair-tasks/{tid_4}/execute", json={"patch_diff": malformed_patch})
    assert r_exec_4.status_code == 200
    assert r_exec_4.json()["status"] == "failed"
    assert_repo_immutability("after_malformed_patch")


# ==============================================================================
# PROOF 5: Diagnosis False Positive Routing
# ==============================================================================


def test_diagnosis_false_positive_routes_to_human_review(fixture_repo: Path):
    """Demonstrates that when diagnosis classifies a finding as false positive or insufficient evidence,

    the task transitions to needs_human_review and no patch is applied.
    """
    db = get_session()
    try:
        repo_row = Repository(
            provider="local",
            display_name="test_fp_repo",
            canonical_location=str(fixture_repo),
            status="active",
        )
        db.add(repo_row)
        db.commit()

        finding_row = FindingORM(
            repository_id=repo_row.id,
            fingerprint="fp-test-fp",
            category="security",
            rule_id="FP-RULE",
            title="Benign sample",
            severity="low",
            confidence="low",
            status="in-repair",
            source_scanner="secrets-regex",
        )
        db.add(finding_row)
        db.commit()

        task_row = RepairTask(
            finding_id=finding_row.id,
            base_commit_sha="",
            status="queued",
            current_stage="queued",
        )
        db.add(task_row)
        db.commit()

        # Mock LLM provider that returns FALSE_POSITIVE diagnosis
        fp_report = DiagnosisReport(
            finding_id=finding_row.id,
            rule_id="FP-RULE",
            assessment=FindingAssessment.FALSE_POSITIVE,
            confidence=0.98,
            explanation="Test finding is actually an intentional public test fixture.",
            recommended_action="dismiss_false_positive",
        )
        mock_provider = FakeLLMProvider(response=fp_report.model_dump())

        res = execute_repair(
            db=db,
            task_id=task_row.id,
            patch_diff=None,
            llm_provider=mock_provider,
        )

        assert res["status"] == "needs_human_review"
        assert "false_positive" in res["reason"]

        db.refresh(task_row)
        assert task_row.status == "needs_human_review"
    finally:
        db.close()
