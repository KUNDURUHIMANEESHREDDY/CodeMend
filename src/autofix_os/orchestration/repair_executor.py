"""Repair execution service (single verified repair vertical slice).

Every repository-controlled command in this slice -- the repository's own test
suite, and nothing else -- runs through the sandbox execution seam
(:mod:`autofix_os.sandbox.executor`), gated by the fail-closed preflight in
:mod:`autofix_os.sandbox.preflight`. The operator's ``sandbox.runtime`` decision
and the actual behaviour cannot diverge: a ``docker`` runtime that is not usable
refuses the repair before the worktree is created instead of silently running
untrusted repository code on the host.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.config.loader import load_config
from autofix_os.config.schema import AutoFixConfig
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
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.contract import ProviderContractError
from autofix_os.llm.llm import LLMProvider, llm_provider_is_disabled
from autofix_os.orchestration.state_machine import transition
from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.patching.patcher import apply_unified_diff, changed_files, generate_diff
from autofix_os.planning.engine import PlanningEngine
from autofix_os.repository import create_worktree, get_head_sha, remove_worktree
from autofix_os.sandbox.executor import build_executor
from autofix_os.sandbox.preflight import require_repair_sandbox
from autofix_os.sandbox.seam import scanner_seam_scope
from autofix_os.scanners.adapter import ScannerStatus
from autofix_os.scanners.registry import build_scanner, default_scanners
from autofix_os.schemas.diagnosis import FindingAssessment
from autofix_os.verification.gate import CheckResult, evaluate


class RepairEntityNotFoundError(AutoFixError, ValueError):
    """Raised when a repair task references a missing finding or repository.

    Also derives from ``ValueError`` so existing ``except ValueError`` callers
    (e.g. the HTTP layer, which maps these to 404) keep working while callers
    that understand the domain taxonomy still get a typed ``AutoFixError``.
    """


def _pytest_ran_a_test(output: str) -> bool:
    """True when pytest reports that at least one test was executed.

    ``pytest --collect-only`` exits 0 after collecting tests without running
    any of them. Treating that as a pass would let a repository neuter its own
    suite and still be labelled verified.
    """
    lowered = (output or "").lower()
    if "no tests ran" in lowered:
        return False
    return any(marker in lowered for marker in (" passed", " failed", " error"))


#: Named non-repair: no deterministic fixer applies and the run forbids a model.
NO_DETERMINISTIC_FIXER_REASON = (
    "no deterministic fixer applies to this finding; a model is required and "
    "--no-model forbids one"
)
#: Named non-repair: nothing was supplied and no deterministic fixer applies.
NO_PATCH_SOURCE_REASON = "no patch was supplied and no deterministic fixer applies"


def _deterministic_patch(
    executor: Any, worktree: Path, finding: FindingORM, base_sha: str
) -> str | None:
    """Generate a patch from deterministic fixers only -- never from a model.

    The ruff auto-fix/format pair is the only fixer in this slice. It is scoped
    to the finding's own file (a repair must not reformat unrelated files, and
    never the suite that grades it) and it runs through the executor seam, so
    patch generation is repository code executed under the declared sandbox
    runtime like everything else. Returns ``None`` when no fixer applies.
    """
    target_file = str(getattr(finding, "file_path", "") or "").replace("\\", "/")
    if not target_file.endswith(".py"):
        return None
    executor.run(
        ["ruff", "check", "--fix", target_file], cwd=worktree, timeout=120, writable=True
    )
    executor.run(["ruff", "format", target_file], cwd=worktree, timeout=120, writable=True)
    diff = generate_diff(worktree, base_sha) if base_sha else ""
    return diff if diff.strip() else None


#: Scanner id of the regex secret scanner used for the legacy rescan.
_SECRET_RESCAN_ID = "secrets-regex"


def _run_scanner(executor: Any, adapter: Any, worktree: Path) -> Any:
    """Run one scanner adapter under the sandbox runtime.

    The seam is context-local and covers exactly the scanner run, so a later
    operation in the same process is back on the host path instead of running
    against a broker that was gone.
    """
    with scanner_seam_scope(executor):
        return adapter.run(str(worktree))


def _secret_rescan(
    config: AutoFixConfig, worktree: Path, executor: Any = None
) -> CheckResult:
    """Rescan the patched worktree for secrets, and report what happened.

    The adapter is built through the registry, so the scanner plug-in contract
    applies: a plug-in that breaks the contract answers with an explicit
    failure result instead of a clean scan.

    The verdict comes from the result *status*, never from the absence of
    findings. Only a completed scan without a secret finding passes. A scan
    that did not run (``unsupported``, ``not_installed``, ``skipped``,
    ``timed_out``) proves nothing and is reported as ``inconclusive`` -- the
    rule the verification engine applies -- while a failed scan (a contract
    violation, a plug-in bug, a tool error) is an explicit failure. An adapter
    that raises cannot abort the repair either: it becomes a failed check.
    """
    try:
        adapter = build_scanner(_SECRET_RESCAN_ID, config.scanners.tool_paths)
        with scanner_seam_scope(executor):
            result = adapter.run(str(worktree), timeout=config.scanners.timeout_seconds)
    except Exception as exc:  # a broken plug-in must not abort the repair
        return CheckResult(
            check_type="secret_rescan",
            command=_SECRET_RESCAN_ID,
            status="failed",
            exit_code=1,
            required=True,
            output=f"secret scanner raised {type(exc).__name__}: {exc}",
        )
    if result.status != ScannerStatus.COMPLETED.value:
        failed = result.status == ScannerStatus.FAILED.value
        return CheckResult(
            check_type="secret_rescan",
            command=_SECRET_RESCAN_ID,
            status="failed" if failed else "inconclusive",
            exit_code=1 if failed else None,
            required=True,
            output=(
                f"secret scanner did not complete: {result.status}"
                f" {result.reason or result.error or ''}"
            ).strip(),
        )
    secret_rules = sorted(
        {
            str(finding.get("rule_id", ""))
            for finding in result.findings
            if isinstance(finding, dict) and str(finding.get("rule_id", "")).startswith("SECRET")
        }
    )
    return CheckResult(
        check_type="secret_rescan",
        command=_SECRET_RESCAN_ID,
        status="failed" if secret_rules else "passed",
        exit_code=1 if secret_rules else 0,
        required=True,
        output=(
            "secret findings present: " + ", ".join(secret_rules)
            if secret_rules
            else "no secret findings"
        ),
    )


def execute_repair(
    db: Session,
    task_id: str,
    patch_diff: str | None = None,
    llm_provider: LLMProvider | None = None,
    extra_checks: list[CheckResult] | None = None,
    diff_policy: DiffPolicy | None = None,
    config: AutoFixConfig | None = None,
) -> dict[str, Any]:
    task = db.query(RepairTask).filter(RepairTask.id == task_id).first()
    if task is None:
        raise ValueError("task not found")
    finding = db.query(FindingORM).filter(FindingORM.id == task.finding_id).first()
    if finding is None:
        raise RepairEntityNotFoundError(
            f"Finding not found: {task.finding_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG
        )
    repo = db.query(Repository).filter(Repository.id == finding.repository_id).first()
    if repo is None:
        raise RepairEntityNotFoundError("Repository record not found", ExitCode.INTERNAL_ERROR)

    # transition queued -> preparing
    task.status = transition(task.status, "preparing")
    task.current_stage = "preparing"
    db.commit()

    repo_path = Path(repo.canonical_location)

    # Repository tests are untrusted code. Resolve the effective configuration
    # (the passed-in one, or the operator's own config/env for this repository)
    # and refuse *before* creating a worktree or any other side effect unless the
    # declared runtime is genuinely usable. There is no silent downgrade to host
    # execution: ``process`` is the explicit trusted-local opt-in and says so.
    if config is None:
        config, _paths = load_config(repo_path=repo_path)
    require_repair_sandbox(config)
    executor = build_executor(config)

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

    # Model assistance. Under --no-model (or with no provider supplied) there is
    # no model output at all: no provider is contacted, and in particular the
    # FakeLLMProvider test double is not stood in as a stand-in. The repair is
    # then restricted to deterministic fixers, and the attempt records that
    # model assistance did not run instead of inventing a diagnosis.
    provider = llm_provider
    model_disabled = llm_provider_is_disabled(provider)

    diagnosis_report = None
    if model_disabled or provider is None:
        diagnosis_json = json.dumps(
            {
                "assessment": "not_run",
                "explanation": (
                    "Model assistance is disabled for this run; the repair is limited "
                    "to deterministic fixers."
                ),
            }
        )
    else:
        diagnosis_engine = DiagnosisEngine(llm_provider=provider)
        try:
            diagnosis_report = diagnosis_engine.diagnose_finding(
                finding=finding, repo_path=worktree
            )
            diagnosis_json = diagnosis_report.model_dump_json()
        except ProviderContractError as exc:
            # The provider broke the output contract: no part of the payload is
            # used, the deterministic path takes over, and the reason is named
            # so the operator sees why the model was dropped.
            diagnosis_report = None
            diagnosis_json = json.dumps(
                {
                    "assessment": "unavailable",
                    "explanation": (
                        "Provider output rejected by the provider contract "
                        f"({exc.reason.value}); the deterministic path was used."
                    ),
                }
            )
        except Exception:
            diagnosis_report = None
            diagnosis_json = json.dumps(
                {"assessment": "unavailable", "explanation": "Diagnosis provider failed."}
            )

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

    if model_disabled or provider is None:
        plan_json = json.dumps(
            {"strategy": "deterministic fixers only", "model_assistance": "disabled"}
        )
    else:
        planning_engine = PlanningEngine(llm_provider=provider)
        try:
            if diagnosis_report:
                repair_plan = planning_engine.create_repair_plan(
                    diagnosis=diagnosis_report, finding=finding, repo_path=worktree
                )
                plan_json = repair_plan.model_dump_json()
            else:
                plan_json = json.dumps({"strategy": "Direct patch application"})
        except ProviderContractError as exc:
            plan_json = json.dumps(
                {
                    "strategy": "Direct patch application",
                    "reason": (
                        "Provider output rejected by the provider contract "
                        f"({exc.reason.value}); the deterministic path was used."
                    ),
                }
            )
        except Exception:
            plan_json = json.dumps({"strategy": "Direct patch application"})

    attempt.plan = plan_json
    db.commit()

    # Stage: patching
    task.status = transition(task.status, "patching")
    task.current_stage = "patching"
    attempt.status = "patching"
    db.commit()

    # No patch was supplied: the only remaining source is a deterministic fixer.
    # A patch is never sourced from model output here -- under --no-model there
    # is no provider at all, and even with one this slice's diffs come from the
    # caller. When no fixer applies the outcome is a named non-repair, not a
    # silent success and not a fabricated patch.
    generated = False
    if not patch_diff:
        patch_diff = _deterministic_patch(executor, worktree, finding, base_sha)
        generated = patch_diff is not None
    if not patch_diff:
        reason = NO_DETERMINISTIC_FIXER_REASON if model_disabled else NO_PATCH_SOURCE_REASON
        attempt.status = "unresolved"
        attempt.result_summary = reason
        attempt.finished_at = datetime.now(UTC)
        # patching -> verifying -> unresolved uses the existing state vocabulary
        # for "there is nothing to verify"; no new state or exit code is invented.
        task.status = transition(task.status, "verifying")
        task.status = transition(task.status, "unresolved")
        task.current_stage = task.status
        task.outcome_reason = reason
        db.commit()
        remove_worktree(repo_path, worktree)
        return {
            "status": task.status,
            "reason": reason,
            "attempt_id": attempt.id,
            "exit_code": ExitCode.REPAIR_UNVERIFIED_OR_REJECTED.value,
            "changed_files": [],
        }

    # Validate diff against DiffPolicy if patch provided. Build it from the
    # effective config so the operator's policy.protected_paths are enforced on
    # this pre-check too, not only at the verification gate.
    policy = diff_policy or DiffPolicy.from_config(config)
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

    # apply patch. A diff produced by a deterministic fixer describes changes
    # that are already in the worktree; applying it a second time would fail.
    applied = (
        True
        if generated
        else (apply_unified_diff(worktree, patch_diff) if patch_diff else True)
    )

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

    # 1. Run unit tests if present, through the executor seam.
    has_tests = any((worktree / name).is_dir() for name in ("tests", "test"))
    if has_tests:
        test_dirs = [name for name in ("tests", "test") if (worktree / name).is_dir()]
        if executor.runtime == "process" and shutil.which("pytest") is None:
            cr = CheckResult(
                check_type="unit_tests",
                command="python -m pytest -q",
                status="failed",
                required=True,
                output=(
                    "A test suite exists but pytest is not installed in the "
                    f"{executor.runtime} execution environment."
                ),
            )
        else:
            # The suite that judges the patch is the repository's own, so its
            # pytest configuration is untrusted input: `addopts = "--collect-only"`
            # or a narrowed `python_files` would let a repository neuter its own
            # tests and still exit 0. Override the collection settings exactly as
            # the verification engine does, then require that a test really ran.
            proc = executor.run(
                executor.python_command(
                    "-m",
                    "pytest",
                    "-q",
                    "-o",
                    "addopts=",
                    "-o",
                    "python_files=test_*.py *_test.py",
                    "-o",
                    "python_classes=Test*",
                    "-o",
                    "python_functions=test*",
                    *test_dirs,
                ),
                cwd=worktree,
                timeout=300,
                writable=True,
            )
            cr = CheckResult(
                check_type="unit_tests",
                command="python -m pytest -q (runtime=" + executor.runtime + ")",
                status="failed" if proc.timed_out or proc.exit_code != 0 else "passed",
                exit_code=proc.exit_code,
                duration_seconds=proc.duration_seconds,
                output=(proc.stdout + proc.stderr)[-8000:],
                required=True,
            )
        if cr.status == "passed" and not _pytest_ran_a_test(cr.output):
            cr = replace(
                cr,
                status="failed",
                output=(cr.output or "")
                + "\n[repofix] pytest reported no executed test, so the suite cannot "
                "confirm the repair. The repository's pytest configuration may have "
                "suppressed collection.",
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
            rescan_result = _run_scanner(executor, matching_scanner, worktree)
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
        except Exception:
            pass

    # 3. Always run Secrets rescan on changed worktree for credential safety
    cr_sec = _secret_rescan(config, worktree, executor)
    checks.append(cr_sec)
    vc_sec = VerificationCheck(
        repair_attempt_id=attempt.id,
        check_type="secret_rescan",
        command_or_rule=cr_sec.command,
        status=cr_sec.status,
        exit_code=cr_sec.exit_code,
        duration_seconds=0.0,
        output_reference=cr_sec.output[:2000] if cr_sec.output else None,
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
