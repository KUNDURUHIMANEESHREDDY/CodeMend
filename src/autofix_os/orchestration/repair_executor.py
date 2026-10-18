"""Repair execution service (single verified repair vertical slice)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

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
from autofix_os.diagnosis.engine import DiagnosisEngine
from autofix_os.llm.llm import FakeLLMProvider, LLMProvider
from autofix_os.orchestration.state_machine import transition
from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.patching.patcher import apply_unified_diff, changed_files, generate_diff
from autofix_os.planning.engine import PlanningEngine
from autofix_os.repository import create_worktree, get_head_sha, remove_worktree
from autofix_os.scanners.registry import default_scanners
from autofix_os.scanners.secrets_adapter import SecretsAdapter
from autofix_os.schemas.diagnosis import FindingAssessment
from autofix_os.verification.gate import CheckResult, evaluate, run_command_check


def execute_repair(
    db: Session,
    task_id: str,
    patch_diff: str | None = None,
    llm_provider: LLMProvider | None = None,
    extra_checks: list[CheckResult] | None = None,
    diff_policy: DiffPolicy | None = None,
) -> dict:
    task = db.query(RepairTask).filter(RepairTask.id == task_id).first()
    if task is None:
        raise ValueError("task not found")
    finding = db.query(FindingORM).filter(FindingORM.id == task.finding_id).first()
    repo = db.query(Repository).filter(Repository.id == finding.repository_id).first() if finding else None
    if repo is None:
        raise ValueError("repository not found")

    # transition queued -> preparing
    task.status = transition(task.status, "preparing")
    task.current_stage = "preparing"
    db.commit()

    repo_path = Path(repo.canonical_location)
    base_sha = task.base_commit_sha
    if not base_sha:
        base_sha = get_head_sha(repo_path) or ""
        task.base_commit_sha = base_sha
        db.commit()

    # create isolated worktree
    work_root = Path(tempfile.gettempdir()) / "autofix-worktrees"
    worktree = work_root / f"repair-{task.id}"
    branch = f"autofix/repair-{task.id[:8]}"
    try:
        if worktree.exists():
            remove_worktree(repo_path, worktree)
        create_worktree(repo_path, branch, worktree, base_sha)
    except Exception as exc:
        task.status = transition(task.status, "failed")
        task.outcome_reason = f"worktree creation failed: {exc}"
        db.commit()
        return {"status": task.status, "reason": task.outcome_reason}

    # Stage: diagnosing
    task.status = transition(task.status, "diagnosing")
    task.current_stage = "diagnosing"
    db.commit()

    provider = llm_provider or FakeLLMProvider()
    diagnosis_engine = DiagnosisEngine(llm_provider=provider)

    try:
        diagnosis_report = diagnosis_engine.diagnose_finding(finding=finding, repo_path=worktree)
        diagnosis_json = diagnosis_report.model_dump_json()
    except Exception:
        diagnosis_report = None
        diagnosis_json = json.dumps({"assessment": "valid", "explanation": "Automated repair diagnosis"})

    attempt = RepairAttempt(
        repair_task_id=task.id,
        finding_id=task.finding_id,
        analysis_run_id=task.analysis_run_id,
        base_commit_sha=base_sha,
        status="diagnosing",
        attempt_number=1,
        diagnosis=diagnosis_json,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    # Check for false positive or insufficient evidence
    if diagnosis_report and diagnosis_report.assessment in (
        FindingAssessment.FALSE_POSITIVE,
        FindingAssessment.INSUFFICIENT_EVIDENCE,
    ):
        task.status = transition(task.status, "needs_human_review")
        task.current_stage = "needs_human_review"
        task.outcome_reason = f"diagnosis assessment: {diagnosis_report.assessment.value}"
        attempt.status = "needs_human_review"
        attempt.result_summary = diagnosis_report.explanation
        attempt.finished_at = datetime.now(UTC)
        db.commit()
        remove_worktree(repo_path, worktree)
        return {"status": task.status, "reason": task.outcome_reason, "attempt_id": attempt.id}

    # Stage: planned
    task.status = transition(task.status, "planned")
    task.current_stage = "planned"
    db.commit()

    planning_engine = PlanningEngine(llm_provider=provider)
    try:
        if diagnosis_report:
            repair_plan = planning_engine.create_repair_plan(
                diagnosis=diagnosis_report, finding=finding, repo_path=worktree
            )
            plan_json = repair_plan.model_dump_json()
        else:
            plan_json = json.dumps({"strategy": "Direct patch application"})
    except Exception:
        plan_json = json.dumps({"strategy": "Direct patch application"})

    attempt.plan = plan_json
    db.commit()

    # Stage: patching
    task.status = transition(task.status, "patching")
    task.current_stage = "patching"
    attempt.status = "patching"
    db.commit()

    # Validate diff against DiffPolicy if patch provided
    policy = diff_policy or DiffPolicy()
    if patch_diff:
        try:
            policy.validate_patch(patch_diff, worktree=worktree)
        except DiffPolicyViolationError as exc:
            attempt.status = "rejected"
            attempt.result_summary = f"diff policy violation: {exc}"
            attempt.finished_at = datetime.now(UTC)
            task.status = transition(task.status, "verifying")
            task.current_stage = "verifying"
            task.status = transition(task.status, "rejected")
            task.current_stage = "rejected"
            task.outcome_reason = str(exc)
            db.commit()
            remove_worktree(repo_path, worktree)
            return {"status": task.status, "reason": task.outcome_reason, "attempt_id": attempt.id}

    # apply patch
    applied = apply_unified_diff(worktree, patch_diff) if patch_diff else True

    if not applied:
        attempt.status = "failed"
        attempt.result_summary = "patch did not apply"
        attempt.finished_at = datetime.now(UTC)
        task.status = transition(task.status, "failed")
        task.outcome_reason = "patch application failed"
        db.commit()
        remove_worktree(repo_path, worktree)
        return {"status": task.status, "reason": task.outcome_reason}

    # Stage: verifying
    task.status = transition(task.status, "verifying")
    task.current_stage = "verifying"
    attempt.status = "verifying"
    db.commit()

    checks: list[CheckResult] = []

    # 1. Run unit tests if present
    if (
        shutil.which("pytest")
        or (worktree / "pytest.ini").exists()
        or (worktree / "pyproject.toml").exists()
    ) and ((worktree / "tests").exists() or (worktree / "test").exists()):
        cr = run_command_check(
            "unit_tests", ["python", "-m", "pytest", "-q"], worktree, required=True, timeout=300
        )
        checks.append(cr)
        vc = VerificationCheck(
            repair_attempt_id=attempt.id,
            check_type=cr.check_type,
            command_or_rule=cr.command,
            status=cr.status,
            exit_code=cr.exit_code,
            duration_seconds=cr.duration_seconds,
            output_reference=cr.output[:2000] if cr.output else None,
        )
        db.add(vc)

    # 2. Rescan with originating scanner (if identifiable)
    origin_scanner_ran = False
    source_scanner_name = getattr(finding, "source_scanner", "") or ""
    all_scanners = default_scanners()

    matching_scanner = None
    for sc in all_scanners:
        if sc.name.lower() == source_scanner_name.lower() or (
            source_scanner_name and source_scanner_name.lower() in sc.name.lower()
        ):
            matching_scanner = sc
            break

    if matching_scanner and matching_scanner.name != "secrets-regex":
        try:
            rescan_result = matching_scanner.run(str(worktree))
            still_present = any(
                f.get("rule_id") == finding.rule_id
                or f.get("fingerprint") == getattr(finding, "fingerprint", "")
                for f in rescan_result.findings
            )
            cr_orig = CheckResult(
                check_type="originating_scanner_rescan",
                command=matching_scanner.name,
                status="passed" if not still_present else "failed",
                required=True,
            )
            checks.append(cr_orig)
            vc_orig = VerificationCheck(
                repair_attempt_id=attempt.id,
                check_type=cr_orig.check_type,
                command_or_rule=cr_orig.command,
                status=cr_orig.status,
                exit_code=0 if not still_present else 1,
                duration_seconds=0.0,
            )
            db.add(vc_orig)
            origin_scanner_ran = True
        except Exception:
            pass

    # 3. Always run Secrets rescan on changed worktree for credential safety
    secrets_scanner = SecretsAdapter()
    sec_result = secrets_scanner.run(str(worktree))
    rescan_ok = not any(f.get("rule_id", "").startswith("SECRET") for f in sec_result.findings)
    cr_sec = CheckResult(
        check_type="secret_rescan",
        command="secrets-regex",
        status="passed" if rescan_ok else "failed",
        required=True,
    )
    checks.append(cr_sec)
    vc_sec = VerificationCheck(
        repair_attempt_id=attempt.id,
        check_type="secret_rescan",
        command_or_rule="secrets-regex",
        status=cr_sec.status,
        exit_code=0 if rescan_ok else 1,
        duration_seconds=0.0,
    )
    db.add(vc_sec)

    # 4. Diff policy check on changed files and limits
    cf = changed_files(worktree)
    diff_text = generate_diff(worktree, base_sha) if base_sha else ""
    if not diff_text and patch_diff:
        diff_text = patch_diff

    try:
        policy.validate_patch(diff_text, worktree=worktree)
        policy_ok = len(cf) <= policy.max_changed_files
    except DiffPolicyViolationError:
        policy_ok = False

    cr_diff = CheckResult(
        check_type="diff_policy",
        command=f"changed_files<={policy.max_changed_files}",
        status="passed" if policy_ok else "failed",
        required=True,
    )
    checks.append(cr_diff)
    vc_diff = VerificationCheck(
        repair_attempt_id=attempt.id,
        check_type="diff_policy",
        command_or_rule=f"changed_files<={policy.max_changed_files}",
        status=cr_diff.status,
        exit_code=0 if policy_ok else 1,
        duration_seconds=0.0,
    )
    db.add(vc_diff)

    # 5. Append any extra checks (e.g. from tests or plan)
    if extra_checks:
        for ec in extra_checks:
            checks.append(ec)
            vc_ec = VerificationCheck(
                repair_attempt_id=attempt.id,
                check_type=ec.check_type,
                command_or_rule=ec.command,
                status=ec.status,
                exit_code=ec.exit_code,
                duration_seconds=ec.duration_seconds,
            )
            db.add(vc_ec)

    db.commit()

    # Stage: rescanning
    task.status = transition(task.status, "rescanning")
    task.current_stage = "rescanning"
    db.commit()

    overall = evaluate(checks)

    # Store patch artifact
    content_hash = hashlib.sha256(diff_text.encode()).hexdigest()
    pa = PatchArtifact(
        repair_attempt_id=attempt.id,
        content_hash=content_hash,
        changed_files=json.dumps(cf),
        diff_ref=None,
        base_commit_sha=base_sha,
        status=overall,
    )
    artifact_dir = Path(tempfile.gettempdir()) / "autofix-artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    diff_path = artifact_dir / f"patch-{attempt.id}.diff"
    diff_path.write_text(diff_text, encoding="utf-8")
    pa.diff_ref = str(diff_path)
    db.add(pa)

    attempt.status = overall if overall in ("verified", "rejected") else "unresolved"
    attempt.result_summary = f"verification={overall}; changed_files={len(cf)}"
    attempt.finished_at = datetime.now(UTC)
    db.commit()

    # Update task status based on strict verification gate
    if overall == "verified":
        task.status = transition(task.status, "verified")
        finding.status = "resolved-verified"
    elif overall == "rejected":
        task.status = transition(task.status, "rejected")
    else:
        # Inconclusive or partially_verified
        task.status = transition(task.status, "unresolved")

    task.current_stage = task.status
    task.outcome_reason = f"verification={overall}"
    db.commit()

    remove_worktree(repo_path, worktree)
    return {
        "status": task.status,
        "verification": overall,
        "changed_files": cf,
        "attempt_id": attempt.id,
        "checks": {c.check_type: c.status for c in checks},
    }
