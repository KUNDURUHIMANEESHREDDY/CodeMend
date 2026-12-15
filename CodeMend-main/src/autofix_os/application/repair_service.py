"""Repair application service: isolated worktree repair, diagnosis, planning, patching, and independent verification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from sqlalchemy.orm import Session

from autofix_os.application.apply_service import REFUSAL_EXIT_CODES
from autofix_os.artifacts.registry import ArtifactRegistry
from autofix_os.config.profiles import INTERNAL_TO_SPEC
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.diagnosis.engine import DiagnosisEngine
from autofix_os.domain.errors import AutoFixError, PolicyViolationError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm import build_llm_provider
from autofix_os.llm.contract import ProviderContractError
from autofix_os.llm.llm import LLMProvider, llm_provider_is_disabled
from autofix_os.orchestration.repair_executor import NO_DETERMINISTIC_FIXER_REASON
from autofix_os.orchestration.run_state_machine import (
    AGENT,
    EXECUTION_MODES,
    MODE_ASSIST,
    RunState,
    RunStateTracker,
    RunTransitionRefused,
    TransitionContext,
    persist_run_status,
    policy_summary,
    recorded_states,
)
from autofix_os.orchestration.run_state_machine import (
    Approval as GuardApproval,
)
from autofix_os.orchestration.state_machine import transition
from autofix_os.patching.diff_policy import DiffPolicy, evaluate_diff_policy
from autofix_os.patching.patcher import apply_unified_diff, changed_files, generate_diff
from autofix_os.persistence.run_records import record_command, record_plan
from autofix_os.planning.engine import PlanningEngine
from autofix_os.policy.policy import eligible_for_autorepair, policy_digest
from autofix_os.policy.risk_tiers import classify_risk
from autofix_os.repository.git_adapter import create_worktree, get_head_sha, remove_worktree
from autofix_os.sandbox.executor import build_executor
from autofix_os.sandbox.preflight import require_repair_sandbox
from autofix_os.schemas.diagnosis import DiagnosisReport
from autofix_os.telemetry.logging import get_logger
from autofix_os.verification.engine import VerificationEngine

logger = get_logger("repair_service")


def _effective_mode(run_type: str | None) -> str:
    """The operator-facing mode this repair runs in.

    The CLI resolves ``--mode`` into an internal mode (``propose`` for
    ``assist``, ``autofix`` for ``safe-auto``) and the scan records that
    internal mode on the run, so the effective mode is read back from the run
    instead of from ``general.mode``: the CLI never rewrites it, and its
    default is the read-only ``audit``. A run that records no executable mode
    was not scanned for repair, and the repair then runs with assist
    semantics -- a candidate patch in a disposable worktree, with acceptance
    left to a separate, explicit, operator-approved step.
    """
    mode = INTERNAL_TO_SPEC.get((run_type or "").strip().lower(), "")
    return mode if mode in EXECUTION_MODES else MODE_ASSIST


def _contract_rejection_reason(exc: ProviderContractError) -> str:
    """Name the contract violation, in the HTTP repair path's wording.

    ``orchestration/repair_executor.py`` already degrades this way, so the CLI
    path names the same event the same way.
    """
    return (
        "Provider output rejected by the provider contract "
        f"({exc.reason.value}); the deterministic path was used."
    )


def _deterministic_plan(reason: str) -> dict[str, Any]:
    """The plan used when no model plan may be used.

    The reason belongs to the plan and not only to the attempt's diagnosis:
    the plan row is the audit trail's record of what was going to be done.
    """
    return {"strategy": "deterministic fixers only", "reason": reason}


@dataclass
class RepairResult:
    task_id: str
    attempt_id: str
    finding_id: str
    status: str  # verified | rejected | inconclusive | failed
    patch_diff: str
    verification_checks: list[dict[str, Any]]
    exit_code: ExitCode
    summary: str
    #: The run-state walk this attempt actually performed (plain state names).
    state_history: list[str] = field(default_factory=list)
    #: Version of the plan that covers this attempt.
    plan_version: int = 1
    #: How many REPLAN transitions the walk made.
    replan_count: int = 0


class RepairService:
    def __init__(
        self,
        config: AutoFixConfig,
        artifacts_dir: Path,
        worktrees_dir: Path,
        llm_provider: LLMProvider | None = None,
    ) -> None:
        self.config = config
        self.artifacts_dir = Path(artifacts_dir)
        self.artifacts_registry = ArtifactRegistry(artifacts_dir)
        self.worktrees_dir = worktrees_dir
        self.worktrees_dir.mkdir(parents=True, exist_ok=True)
        self._llm_provider = llm_provider
        self._diagnosis_engine: DiagnosisEngine | None = None
        self._planning_engine: PlanningEngine | None = None

    @property
    def llm_provider(self) -> LLMProvider:
        """Build the provider on first use.

        Report-only and propose-only runs never diagnose, so a bad ``[llm]``
        configuration must not block scanning (eager construction made a missing
        key fail every command).
        """
        if self._llm_provider is None:
            self._llm_provider = build_llm_provider(self.config)
        return self._llm_provider

    def _engines(self) -> tuple[DiagnosisEngine, PlanningEngine]:
        if self._diagnosis_engine is None:
            self._diagnosis_engine = DiagnosisEngine(self.llm_provider)
            self._planning_engine = PlanningEngine(self.llm_provider)
        assert self._planning_engine is not None
        return self._diagnosis_engine, self._planning_engine

    def _transition_context(
        self,
        db: Session,
        run: AnalysisRun,
        repo: Repository,
        *,
        sandbox_available: bool,
    ) -> TransitionContext:
        """The evidence every guarded edge of this walk is re-checked against.

        None of it is read back from run state: the policy digest, version
        and summary come from the configuration in force now, the base commit
        is the repository's current HEAD, and the run's recorded digest and
        base commit are the values they must still match. The sandbox
        evidence is the result of the preflight this flow already ran, so the
        runtime is not probed a second time.
        """
        live_digest = policy_digest(self.config)
        recorded_digest = run.policy_digest or live_digest
        base_commit = get_head_sha(Path(repo.canonical_location)) or run.base_commit_sha
        return TransitionContext(
            actor="autofix_repair",
            role=AGENT,
            mode=_effective_mode(run.run_type),
            policy_digest=live_digest,
            policy_version=str(self.config.schema_version),
            policy_summary=policy_summary(self.config),
            sandbox_available=sandbox_available,
            base_commit=base_commit,
            expected_base_commit=run.base_commit_sha,
            # The run's own record of the evidence it planned under. The guard
            # compares the live values against it, so a policy revoked or a
            # base commit moved since the run started refuses the edge.
            approval=GuardApproval(
                approver="autofix_run",
                policy_digest=recorded_digest,
                base_commit=run.base_commit_sha,
            ),
            db=db,
            repository_id=repo.id,
            analysis_run_id=run.id,
        )

    def _refuse(
        self,
        db: Session,
        run: AnalysisRun,
        task: RepairTask,
        attempt: RepairAttempt,
        tracker: RunStateTracker,
        exc: RunTransitionRefused,
    ) -> NoReturn:
        """Stop the run on a refused edge, with the reason named.

        The guard has already chained the refusal into the audit log; the
        task and the attempt are marked failed and the walk is persisted, so
        the refusal is on the record instead of being a silent stop. The task
        is in ``patching`` or ``verifying`` at this point, and both may fail.
        """
        reason = exc.reason.value
        task.status = transition(task.status, "failed")
        task.outcome_reason = f"run transition refused: {reason}: {exc.detail}"
        attempt.status = "failed"
        attempt.result_summary = task.outcome_reason
        tracker.advance(RunState.FAILED)
        db.commit()
        persist_run_status(db, run, tracker)
        raise AutoFixError(
            f"Repair stopped: {exc.detail} ({reason}).",
            REFUSAL_EXIT_CODES.get(exc.reason, ExitCode.REPAIR_UNVERIFIED_OR_REJECTED),
        ) from exc

    def execute_repair_for_finding(
        self,
        db: Session,
        run_id: str,
        finding_id: str,
        custom_diff: str | None = None,
    ) -> RepairResult:
        run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
        if not run:
            raise AutoFixError(f"Analysis run not found: {run_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)

        finding = db.query(FindingORM).filter(FindingORM.id == finding_id).first()
        if not finding:
            raise AutoFixError(f"Finding not found: {finding_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)

        repo = db.query(Repository).filter(Repository.id == finding.repository_id).first()
        if not repo:
            raise AutoFixError("Repository record not found", ExitCode.INTERNAL_ERROR)

        repo_path = Path(repo.canonical_location)
        # Repository tests are untrusted. Refuse before creating any worktree or
        # side effect unless the operator explicitly chose the documented
        # trusted-process runtime. The probe runs exactly once: its result is
        # the sandbox evidence the guard re-checks at every guarded edge.
        require_repair_sandbox(self.config)
        sandbox_available = True
        executor = build_executor(self.config)

        # Tie the run to the exact policy it executes under, healing runs created
        # before the digest was recorded so existing databases keep working.
        digest = policy_digest(self.config)
        if run.policy_digest is None:
            run.policy_digest = digest
            db.commit()

        # The guard re-checks this evidence at every guarded edge of the walk
        # (spec section 6): the policy in force now, the sandbox this flow
        # already probed, and the base commit the run planned against.
        context = self._transition_context(
            db, run, repo, sandbox_available=sandbox_available
        )

        # The run this repair continues already performed created -> precheck ->
        # discover -> baseline_scan: ScanService created the run, ran the
        # scanners, recorded the baseline findings and persisted that walk. The
        # repair flow *continues* it at TRIAGE instead of replaying edges this
        # flow does not perform (precheck -> plan is not a legal edge, and
        # widening the table to allow it would let any caller skip the stages it
        # never ran). A run with no recorded scan walk starts at TRIAGE.
        # From here only the states the flow actually performs are advanced:
        # PLAN, APPLY_CANDIDATE, VERIFY, ACCEPTED_CANDIDATE | REJECTED, and on a
        # rejected candidate with budget left REJECTED -> REPLAN -> PLAN.
        # APPROVAL_REQUIRED belongs to the acceptance command and REPORT to the
        # export command, so neither is faked here. The tracker carries the
        # context, so every edge of this walk is checked against that evidence.
        tracker = RunStateTracker.resume(recorded_states(db, run.id), context=context)

        # Check policy eligibility if not in manual repair
        allowed_cats = self.config.policy.allowed_repair_categories
        is_eligible = eligible_for_autorepair(
            finding.category,
            finding.confidence,
            finding.severity,
            allowed_cats,
        )
        if not is_eligible and not custom_diff:
            raise PolicyViolationError(
                f"Finding '{finding.title}' (category: {finding.category}, severity: {finding.severity}) "
                f"is not eligible for autonomous repair under active policy."
            )

        # 1. Create or retrieve RepairTask
        task = db.query(RepairTask).filter(RepairTask.finding_id == finding.id).first()
        if not task:
            task = RepairTask(
                finding_id=finding.id,
                analysis_run_id=run.id,
                base_commit_sha=run.base_commit_sha,
                status="queued",
            )
            db.add(task)
            db.commit()
            db.refresh(task)

        # 2. State transition: queued -> preparing
        task.status = transition(task.status, "preparing")
        task.current_stage = "preparing"
        db.commit()

        # 3. Create isolated worktree
        worktree_path = self.worktrees_dir / f"repair-{task.id[:12]}"
        branch_name = f"autofix/repair-{task.id[:8]}"
        base_sha = run.base_commit_sha or get_head_sha(repo_path) or "HEAD"

        try:
            if worktree_path.exists():
                remove_worktree(repo_path, worktree_path)
            create_worktree(repo_path, branch_name, worktree_path, base_sha)
        except Exception as exc:
            task.status = transition(task.status, "failed")
            task.outcome_reason = f"Worktree creation failed: {exc}"
            tracker.advance(RunState.FAILED)
            db.commit()
            persist_run_status(db, run, tracker)
            raise AutoFixError(f"Failed to create isolated worktree: {exc}", ExitCode.INTERNAL_ERROR) from exc

        try:
            # 4. State transition: preparing -> diagnosing
            task.status = transition(task.status, "diagnosing")
            task.current_stage = "diagnosing"
            db.commit()

            # The attempt number is the number of attempts this task already
            # has, plus one. A literal 1 would make the attempt cap
            # unreachable: every rejected attempt would look like the first
            # one, so the walk would replan forever.
            prior_attempts = (
                db.query(RepairAttempt)
                .filter(RepairAttempt.repair_task_id == task.id)
                .count()
            )
            attempt = RepairAttempt(
                repair_task_id=task.id,
                finding_id=finding.id,
                analysis_run_id=run.id,
                base_commit_sha=base_sha,
                work_branch=branch_name,
                status="diagnosing",
                attempt_number=prior_attempts + 1,
            )
            db.add(attempt)
            db.commit()
            db.refresh(attempt)

            # Generate diagnosis
            #
            # ``--no-model`` (``llm.provider = none``) means exactly what it
            # says: no provider is contacted and no model output is
            # fabricated, and the test double is not stood in as a stand-in.
            # The repair then continues on the deterministic path only: there
            # is no model diagnosis and no model plan, so the attempt records
            # that model assistance did not run and the patch comes from the
            # deterministic fixer alone. "No fixer applies" is a named
            # non-repair, not a silent success.
            model_disabled = llm_provider_is_disabled(self.llm_provider)
            # A provider that breaks the output contract must not abort the
            # repair: the deterministic path takes over and the reason is
            # named, exactly as the HTTP repair path does. An empty reason
            # means the model output was accepted.
            degraded_reason = ""
            diag_report: DiagnosisReport | None = None
            if model_disabled:
                attempt.diagnosis = json.dumps(
                    {
                        "assessment": "not_run",
                        "explanation": (
                            "Model assistance is disabled for this run; the repair is "
                            "limited to deterministic fixers."
                        ),
                    }
                )
            else:
                diagnosis_engine, planning_engine = self._engines()
                try:
                    diag_report = diagnosis_engine.diagnose_finding(
                        finding, repo_path=repo_path
                    )
                except ProviderContractError as exc:
                    degraded_reason = _contract_rejection_reason(exc)
                    attempt.diagnosis = json.dumps(
                        {
                            "assessment": "unavailable",
                            "explanation": degraded_reason,
                        }
                    )
                else:
                    attempt.diagnosis = json.dumps(diag_report.model_dump())
            db.commit()

            # 5. State transition: diagnosing -> planned
            task.status = transition(task.status, "planned")
            task.current_stage = "planning"
            db.commit()

            risk_tier = classify_risk(
                finding.category, finding.severity, [finding.file_path or ""]
            )
            plan_version = 0
            plan_tasks: list[dict[str, Any]] = []
            if model_disabled:
                # Nothing was planned by a model, so no plan row may claim one
                # was: the attempt records that model assistance was disabled
                # and the deterministic fixer is the only patch source.
                attempt.plan = json.dumps(
                    {
                        "strategy": "deterministic fixers only",
                        "model_assistance": "disabled",
                    }
                )
            else:
                if diag_report is None:
                    # The diagnosis was rejected by the provider contract, so
                    # there is no model diagnosis to plan from: the
                    # deterministic path is the plan, and it is recorded.
                    degraded = _deterministic_plan(degraded_reason)
                    attempt.plan = json.dumps(degraded)
                    plan_tasks = [degraded]
                else:
                    try:
                        repair_plan = planning_engine.create_repair_plan(
                            diag_report, finding, repo_path=repo_path
                        )
                    except ProviderContractError as exc:
                        degraded_reason = degraded_reason or _contract_rejection_reason(exc)
                        degraded = _deterministic_plan(degraded_reason)
                        attempt.plan = json.dumps(degraded)
                        plan_tasks = [degraded]
                    else:
                        attempt.plan = json.dumps(repair_plan.model_dump())
                        plan_tasks = [
                            change.model_dump() for change in repair_plan.proposed_changes
                        ]
                        if not plan_tasks:
                            plan_tasks = [{"strategy": repair_plan.strategy}]
                plan_row = record_plan(
                    db,
                    analysis_run_id=run.id,
                    repair_attempt_id=attempt.id,
                    tasks=plan_tasks,
                    risk_labels=[str(risk_tier)],
                    policy_digest_value=digest,
                )
                plan_version = plan_row.version
            db.commit()

            tracker.advance(RunState.PLAN)

            # 6. State transition: planned -> patching
            task.status = transition(task.status, "patching")
            task.current_stage = "patching"
            db.commit()

            patch_diff = custom_diff
            if not patch_diff:
                # If plan has proposed edits, or mock patch generator
                # For deterministic repair slices:
                # Try formatting / linter autofix for code quality or lint findings
                # Patch generation is repository-controlled work, so it goes
                # through the same sandbox seam as verification instead of a
                # bare host subprocess with the operator's environment. It is
                # scoped to the finding's own file: a repair must not reformat
                # unrelated files, and never the test suite that grades it.
                target_file = (finding.file_path or "").replace("\\", "/")
                if target_file.endswith(".py"):
                    for argv in (
                        ["ruff", "check", "--fix", target_file],
                        ["ruff", "format", target_file],
                    ):
                        result = executor.run(
                            argv, cwd=worktree_path, timeout=120, writable=True
                        )
                        # Not a ScannerExecution and not a VerificationCheck:
                        # these formatter invocations are recorded as commands.
                        record_command(
                            db,
                            analysis_run_id=run.id,
                            repair_attempt_id=attempt.id,
                            argv=argv,
                            exit_code=result.exit_code,
                            timed_out=result.timed_out,
                            duration_seconds=result.duration_seconds,
                            timeout_seconds=120,
                            cwd=str(worktree_path),
                            env_profile=f"sandbox:{executor.runtime}",
                            stdout=result.stdout,
                            stderr=result.stderr,
                        )
                patch_diff = generate_diff(worktree_path, base_sha)

            if not patch_diff or not patch_diff.strip():
                # No patch was produced. Under --no-model the only possible
                # source was a deterministic fixer, so this is the executor's
                # named non-repair; with a model the caller simply supplied no
                # patch. Either way it is a named outcome, not a silent success.
                reason = (
                    NO_DETERMINISTIC_FIXER_REASON
                    if model_disabled
                    else "No patch diff could be generated for finding."
                )
                if degraded_reason:
                    # The model was dropped for a contract violation: the
                    # outcome says so, not only the attempt's diagnosis.
                    reason = f"{degraded_reason} {reason}"
                task.status = transition(task.status, "unresolved")
                task.outcome_reason = reason
                task.current_stage = "unresolved"
                attempt.status = "unresolved"
                attempt.result_summary = reason
                tracker.advance(RunState.FAILED)
                db.commit()
                return RepairResult(
                    task_id=task.id,
                    attempt_id=attempt.id,
                    finding_id=finding.id,
                    status="unresolved",
                    patch_diff="",
                    verification_checks=[],
                    exit_code=ExitCode.REPAIR_UNVERIFIED_OR_REJECTED,
                    summary=reason,
                    state_history=tracker.state_history,
                    plan_version=plan_version,
                    replan_count=tracker.replan_count,
                )

            # Validate patch constraints with diff policy. The operator's own
            # policy is passed in so ``policy.protected_paths`` is enforced here
            # too -- this is a pre-check, and a bare DiffPolicy() would ignore the
            # configured list on the way to the authoritative verification gate.
            diff_decision = evaluate_diff_policy(
                patch_diff, worktree=worktree_path, policy=DiffPolicy.from_config(self.config)
            )
            if not diff_decision.allowed:
                task.status = transition(task.status, "rejected")
                task.outcome_reason = f"Diff policy violation: {diff_decision.rejection_reason}"
                attempt.status = "rejected"
                tracker.advance(RunState.FAILED)
                db.commit()
                raise PolicyViolationError(task.outcome_reason)

            # A custom patch has not been applied yet; a diff generated by
            # `ruff --fix` / `ruff format` describes changes already present in
            # the worktree. Applying the latter a second time would fail.
            if custom_diff and not apply_unified_diff(worktree_path, patch_diff):
                task.status = transition(task.status, "failed")
                task.outcome_reason = "Custom patch did not apply to the isolated worktree."
                attempt.status = "failed"
                tracker.advance(RunState.FAILED)
                db.commit()
                return RepairResult(
                    task_id=task.id,
                    attempt_id=attempt.id,
                    finding_id=finding.id,
                    status="failed",
                    patch_diff=patch_diff,
                    verification_checks=[],
                    exit_code=ExitCode.REPAIR_UNVERIFIED_OR_REJECTED,
                    summary=task.outcome_reason,
                    state_history=tracker.state_history,
                    plan_version=plan_version,
                    replan_count=tracker.replan_count,
                )

            # Persist Patch record
            files_changed = changed_files(worktree_path)
            patch_record = Patch(
                repair_attempt_id=attempt.id,
                diff=patch_diff,
                changed_files=json.dumps(files_changed),
                validation_status="applied_in_sandbox",
            )
            db.add(patch_record)
            db.flush()
            patch_artifact = PatchArtifact(
                repair_attempt_id=attempt.id,
                content_hash=hashlib.sha256(patch_diff.encode("utf-8")).hexdigest(),
                changed_files=json.dumps(files_changed),
                diff_ref=None,
                base_commit_sha=base_sha,
                status="candidate",
            )
            db.add(patch_artifact)
            db.commit()

            # 7. Independent verification. The verifier rebuilds the base commit
            # in its own worktree for CLI verification; here the candidate is
            # already materialized in this isolated worktree, so it verifies that
            # exact reconstruction rather than trusting this process.
            tracker.advance(RunState.APPLY_CANDIDATE)
            task.status = transition(task.status, "verifying")
            task.current_stage = "verifying"
            db.commit()
            tracker.advance(RunState.VERIFY)

            engine = VerificationEngine(
                config=self.config,
                artifacts_dir=self.artifacts_dir,
                worktrees_dir=self.worktrees_dir,
            )
            verification = engine.verify_attempt(
                db,
                attempt,
                patch_diff=patch_diff,
                existing_worktree=worktree_path,
                patch_already_applied=True,
            )
            verified = verification.overall == "verified"
            exit_code = ExitCode.SUCCESS if verified else ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
            summary = verification.summary

            if verified:
                tracker.advance(RunState.ACCEPTED_CANDIDATE)
                persist_run_status(db, run, tracker)
                return RepairResult(
                    task_id=task.id,
                    attempt_id=attempt.id,
                    finding_id=finding.id,
                    status=verification.overall,
                    patch_diff=patch_diff,
                    verification_checks=[
                        {
                            "check_type": check.check_type,
                            "status": check.status,
                            "required": check.required,
                        }
                        for check in verification.checks
                    ],
                    exit_code=exit_code,
                    summary=summary,
                    state_history=tracker.state_history,
                    plan_version=plan_version,
                    replan_count=tracker.replan_count,
                )

            if verification.overall == "rejected":
                # The verifier has already stamped the attempt ``rejected`` (and
                # stored its VerificationCheck rows) before this state is
                # recorded, so REPLAN cannot relabel that failure as a pass.
                tracker.advance(RunState.REJECTED)
                attempt_cap = max(1, int(task.attempt_cap or 1))
                if attempt.attempt_number < attempt_cap:
                    tracker.advance(RunState.REPLAN)
                    replanned = record_plan(
                        db,
                        analysis_run_id=run.id,
                        repair_attempt_id=attempt.id,
                        tasks=plan_tasks,
                        risk_labels=[str(risk_tier)],
                        policy_digest_value=digest,
                        replan_reason=(
                            "verification rejected attempt "
                            f"{attempt.attempt_number}: {summary}"
                        ),
                    )
                    tracker.advance(RunState.PLAN)
                    # The walk really performed rejected -> replan -> plan, so
                    # the history is persisted with all of it: a failed run
                    # must not lose the record of how it got there.
                    persist_run_status(db, run, tracker)
                    return RepairResult(
                        task_id=task.id,
                        attempt_id=attempt.id,
                        finding_id=finding.id,
                        status="replan",
                        patch_diff=patch_diff,
                        verification_checks=[
                            {
                                "check_type": check.check_type,
                                "status": check.status,
                                "required": check.required,
                            }
                            for check in verification.checks
                        ],
                        exit_code=exit_code,
                        summary=(
                            f"{summary} Re-planned as version {replanned.version}; the "
                            "rejected plan and its verification result are preserved."
                        ),
                        state_history=tracker.state_history,
                        plan_version=replanned.version,
                        replan_count=tracker.replan_count,
                    )
                # The attempt budget is spent: the candidate stays rejected and
                # no further plan version is appended. The reason is named, so
                # the end of the walk is not read as a silent success.
                task.status = transition(task.status, "rejected")
                task.current_stage = "rejected"
                task.outcome_reason = (
                    f"attempt cap reached: attempt {attempt.attempt_number} of "
                    f"{attempt_cap} was rejected, so no further plan version was "
                    "appended"
                )
                db.commit()
                return RepairResult(
                    task_id=task.id,
                    attempt_id=attempt.id,
                    finding_id=finding.id,
                    status=verification.overall,
                    patch_diff=patch_diff,
                    verification_checks=[
                        {
                            "check_type": check.check_type,
                            "status": check.status,
                            "required": check.required,
                        }
                        for check in verification.checks
                    ],
                    exit_code=exit_code,
                    summary=f"{summary}; {task.outcome_reason}",
                    state_history=tracker.state_history,
                    plan_version=plan_version,
                    replan_count=tracker.replan_count,
                )
                # The rejection is a terminal outcome of this walk, so the
                # history is persisted: a failed run must not lose the record
                # of how it got there.
                persist_run_status(db, run, tracker)

            # Any other verdict (inconclusive / stale / partial) cannot justify a
            # replan from the same evidence: no decidable result was produced, so
            # the walk ends at FAILED and the attempt is kept for inspection.
            tracker.advance(RunState.FAILED)
            # The walk ended without a decidable result; the history is
            # persisted so that failure is on the record too.
            persist_run_status(db, run, tracker)
            return RepairResult(
                task_id=task.id,
                attempt_id=attempt.id,
                finding_id=finding.id,
                status=verification.overall,
                patch_diff=patch_diff,
                verification_checks=[
                    {
                        "check_type": check.check_type,
                        "status": check.status,
                        "required": check.required,
                    }
                    for check in verification.checks
                ],
                exit_code=exit_code,
                summary=summary,
                state_history=tracker.state_history,
                plan_version=plan_version,
                replan_count=tracker.replan_count,
            )

        except RunTransitionRefused as exc:
            # A guard refused the edge: the run stops here, with the reason
            # named, instead of continuing on evidence that is no longer
            # current. The refusal is already chained into the audit log.
            self._refuse(db, run, task, attempt, tracker, exc)
        finally:
            # Safe cleanup of isolated worktree
            remove_worktree(repo_path, worktree_path)
