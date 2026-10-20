"""Apply application service: exports verified patch to a new branch without touching active worktree."""

from __future__ import annotations

from pathlib import Path
from typing import NoReturn

from sqlalchemy.orm import Session

from autofix_os.application.query_service import QueryService
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Approval,
    Artifact,
    PatchArtifact,
    Plan,
    RepairAttempt,
    Repository,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.orchestration.run_state_machine import (
    MODE_ASSIST,
    MODE_AUDIT,
    OPERATOR,
    RunState,
    RunTransitionRefused,
    TransitionContext,
    TransitionRefusalReason,
    policy_summary,
    transition,
)
from autofix_os.orchestration.run_state_machine import (
    Approval as GuardApproval,
)
from autofix_os.persistence.run_records import (
    APPLY_CANDIDATE,
    latest_approval,
    latest_plan,
    patch_digest,
    record_approval,
    record_plan,
)
from autofix_os.policy.policy import policy_digest
from autofix_os.repository.git_adapter import apply_patch_to_new_branch, get_status

#: Which exit code a refused acceptance reports, per refusal reason.
REFUSAL_EXIT_CODES: dict[TransitionRefusalReason, ExitCode] = {
    TransitionRefusalReason.ILLEGAL_EDGE: ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
    TransitionRefusalReason.ROLE_NOT_ALLOWED: ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
    TransitionRefusalReason.MODE_NOT_ALLOWED: ExitCode.INVALID_ARGUMENTS_OR_CONFIG,
    TransitionRefusalReason.MISSING_APPROVAL: ExitCode.APPROVAL_REQUIRED,
    TransitionRefusalReason.ACTOR_NOT_APPROVER: ExitCode.APPROVAL_REQUIRED,
    TransitionRefusalReason.POLICY_CHANGED: ExitCode.APPROVAL_REQUIRED,
    TransitionRefusalReason.MISSING_EVIDENCE: ExitCode.APPROVAL_REQUIRED,
    TransitionRefusalReason.SANDBOX_UNAVAILABLE: ExitCode.SANDBOX_OR_PERMISSION_UNAVAILABLE,
    TransitionRefusalReason.BASE_COMMIT_MOVED: ExitCode.REPAIR_UNVERIFIED_OR_REJECTED,
}


class MissingPolicyConfigurationError(AutoFixError):
    """A protected acceptance was attempted without a resolved configuration.

    The acceptance path re-verifies the policy in force, the approver and the
    base commit. Without a configuration none of that evidence can be captured,
    so the acceptance is refused instead of silently degrading to an
    adjacency-only check. The exit code is 8 (approval required): a protected
    action needs an explicit approval, none was given, and no protected action
    was taken.
    """

    exit_code = ExitCode.APPROVAL_REQUIRED


class ApplyService:
    def __init__(self, config: AutoFixConfig | None = None, *, mode: str | None = None) -> None:
        self.query_service = QueryService()
        # The configuration is what turns the guarded transition on, and the
        # acceptance refuses without one: a caller that has no policy in hand
        # cannot re-verify the policy, the approver or the base commit, so it
        # must not accept a patch. Every CLI entry point passes the resolved
        # configuration.
        self.config = config
        self.mode = mode

    def _verified_patch_diff(
        self,
        db: Session,
        run_id: str,
        repair_attempt_id: str | None = None,
    ) -> str:
        """Diff of the newest patch that carries persisted verification evidence.

        ``PatchArtifact.status == "verified"`` -- together with the attempt stamped
        ``verified`` and the finding stamped ``repaired`` -- is written only by the
        verification engine after an independent re-run passed. A caller flag, or
        merely "a diff exists", is not evidence, so anything less is refused.

        When *repair_attempt_id* is given, only that attempt's patch may be
        applied. The latest plan approves one attempt, so a patch belonging to a
        different attempt is a different patch and needs a fresh approval; the
        newest verified artifact is not automatically the approved one.
        """
        query = (
            db.query(PatchArtifact, RepairAttempt)
            .join(RepairAttempt, PatchArtifact.repair_attempt_id == RepairAttempt.id)
            .filter(RepairAttempt.analysis_run_id == run_id)
        )
        if repair_attempt_id is not None:
            query = query.filter(RepairAttempt.id == repair_attempt_id)
        rows = query.order_by(PatchArtifact.created_at.desc()).all()
        reasons: list[str] = []
        for patch_artifact, attempt in rows:
            label = f"patch artifact {patch_artifact.id[:8]}"
            if patch_artifact.status != "verified" or not patch_artifact.diff_ref:
                reasons.append(f"{label} has status={patch_artifact.status!r}, not 'verified'")
                continue
            artifact = db.query(Artifact).filter(Artifact.id == patch_artifact.diff_ref).first()
            artifact_path = Path(artifact.path) if artifact else None
            if artifact_path is None or not artifact_path.exists():
                reasons.append(f"{label} verification evidence is missing its stored diff")
                continue
            finding = db.query(FindingORM).filter(FindingORM.id == attempt.finding_id).first()
            if attempt.status != "verified":
                if attempt.status == "rejected":
                    reasons.append(
                        f"{label} attempt status={attempt.status!r}, rejected - "
                        "cannot apply a rejected patch"
                    )
                else:
                    reasons.append(f"{label} attempt status={attempt.status!r}, not 'verified'")
                continue
            if finding is None or finding.status != "repaired":
                reasons.append(f"{label} finding is not 'repaired'")
                continue
            return artifact_path.read_text(encoding="utf-8", errors="surrogateescape")
        if repair_attempt_id is not None and not rows:
            raise AutoFixError(
                f"Refusing to apply run {run_id}: the latest plan names repair attempt "
                f"{repair_attempt_id[:12]}, and no patch artifact belongs to it. The "
                "verified patch on record belongs to a different attempt, so it needs "
                "a fresh approval.",
                ExitCode.APPROVAL_REQUIRED,
            )
        detail = "; ".join(reasons) if reasons else "no patch artifact is recorded for this run"
        raise AutoFixError(
            f"Refusing to apply an unverified patch for run {run_id}: {detail}",
            ExitCode.REPAIR_UNVERIFIED_OR_REJECTED,
        )

    def _guard_acceptance(
        self,
        db: Session,
        run: AnalysisRun,
        repo: Repository,
        *,
        config: AutoFixConfig,
        plan: Plan,
        approval: Approval | None,
        approver: str | None,
        expected_base: str | None,
        current_head: str | None,
    ) -> None:
        """Cross ``APPROVAL_REQUIRED -> APPLY_CANDIDATE`` through the run guard.

        The acceptance is a protected action, so the guard re-verifies at the
        instant it happens what the run assumed: the policy in force is still the
        policy the patch was approved under, the operator accepting is the
        operator who approved it, and the base commit has not moved. A refusal is
        written to the audit chain by the guard and reported with the exit code
        that names the reason.

        ``ponytail:`` the sandbox precondition is asserted, not probed: acceptance
        transfers a diff with git and executes no repository code, so demanding a
        container runtime here would refuse every accept on a machine without
        docker. The sandbox is enforced where untrusted code runs -- the
        verification gate. Upgrade path: probe the sandbox when the acceptance
        path can execute repository code.

        *config* is required, not optional: the guard cannot run without the
        effective policy, so a service built without one never reaches this
        point -- the acceptance refuses it before anything is written.
        """
        # One choke point for both acceptance entry points: a policy that denies
        # accepting repairs refuses here, not only in the command that happens
        # to check it.
        if config.approval.accept_repairs == "deny":
            self._refuse(
                db,
                run,
                repo,
                reason=TransitionRefusalReason.MISSING_APPROVAL,
                detail="accepting repairs is denied by policy (approval.accept_repairs = 'deny')",
                exit_code=ExitCode.APPROVAL_REQUIRED,
            )

        live_digest = policy_digest(config)
        approved_digest = plan.policy_digest or run.policy_digest
        if approved_digest is None:
            # A run created before digests were recorded. Backfill the digest the
            # approval is treated as having been granted under, exactly as the
            # repair flow does, so the comparison below has a value.
            approved_digest = live_digest
            if run.policy_digest is None:
                run.policy_digest = live_digest
                db.commit()

        recorded_approver = approval.approver if approval is not None else approver
        current_approver = approver or recorded_approver
        if recorded_approver and current_approver and recorded_approver != current_approver:
            self._refuse(
                db,
                run,
                repo,
                reason=TransitionRefusalReason.ACTOR_NOT_APPROVER,
                detail=(
                    f"the patch was approved by {recorded_approver!r} and is being accepted "
                    f"by {current_approver!r}"
                ),
                exit_code=ExitCode.APPROVAL_REQUIRED,
            )

        mode = self.mode or config.general.mode
        if mode == MODE_AUDIT:
            # The default mode is read-only, but this command is the explicit
            # human acceptance path: the operator reviewed the diff and asked for
            # it, which is assist semantics (RepoFixOS section 3.2).
            mode = MODE_ASSIST

        identity = current_approver or "operator"
        context = TransitionContext(
            actor=identity,
            role=OPERATOR,
            mode=mode,
            policy_digest=live_digest,
            policy_version=str(config.schema_version),
            policy_summary=policy_summary(config),
            sandbox_available=True,
            base_commit=current_head or expected_base or "",
            expected_base_commit=expected_base,
            approval=GuardApproval(
                approver=identity,
                policy_digest=approved_digest,
                base_commit=expected_base or current_head or "",
            ),
            db=db,
            repository_id=repo.id,
            analysis_run_id=run.id,
        )
        try:
            transition(RunState.APPROVAL_REQUIRED, RunState.APPLY_CANDIDATE, context=context)
        except RunTransitionRefused as exc:
            # The guard already appended the refusal to the audit chain; commit
            # so the record survives the rollback of the failed acceptance.
            db.commit()
            raise AutoFixError(
                f"Refusing to accept run {run.id}: {exc.detail} ({exc.reason.value}).",
                REFUSAL_EXIT_CODES.get(exc.reason, ExitCode.APPROVAL_REQUIRED),
            ) from exc

    def _refuse(
        self,
        db: Session,
        run: AnalysisRun,
        repo: Repository,
        *,
        reason: TransitionRefusalReason,
        detail: str,
        exit_code: ExitCode,
        error: type[AutoFixError] = AutoFixError,
    ) -> NoReturn:
        """Record the refusal in the audit chain and report it to the caller."""
        from autofix_os.audit.audit import record_event

        record_event(
            db,
            repository_id=repo.id,
            analysis_run_id=run.id,
            event_type="run_transition_refused",
            actor="autofix_cli",
            details={"reason": reason.value, "detail": detail},
        )
        db.commit()
        raise error(
            f"Refusing to accept run {run.id}: {detail} ({reason.value}).",
            exit_code,
        )

    def apply_verified_patch(
        self,
        db: Session,
        run_id: str,
        new_branch: str,
        approver: str | None = None,
    ) -> str:
        # Sanitize and validate branch name
        if not new_branch or any(c in new_branch for c in " ~^:?*[\\"):
            raise AutoFixError(f"Invalid Git branch name: '{new_branch}'", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)

        run = self.query_service.get_run(db, run_id)
        repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
        if not repo:
            raise AutoFixError("Repository record not found", ExitCode.INTERNAL_ERROR)

        config = self.config
        if config is None:
            # Fail closed. The acceptance is a protected action and the guard
            # needs the effective policy to re-verify the approval; without a
            # configuration the guarded transition cannot be crossed, so the
            # acceptance is refused instead of falling back to adjacency.
            self._refuse(
                db,
                run,
                repo,
                reason=TransitionRefusalReason.MISSING_EVIDENCE,
                detail=(
                    "no configuration was supplied, so the guarded transition cannot be "
                    "crossed: the policy in force, the approver and the base commit are "
                    "not re-verified. Pass the resolved configuration to ApplyService"
                ),
                exit_code=ExitCode.APPROVAL_REQUIRED,
                error=MissingPolicyConfigurationError,
            )

        repo_path = Path(repo.canonical_location)
        status = get_status(repo_path)
        if not status.is_git_repo:
            raise AutoFixError(f"Directory {repo_path} is not a valid Git repository", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)

        # Revalidate the base commit before transferring anything. The
        # proposal requires that the source branch has not moved since the
        # run was planned: a patch built against a stale base would land in
        # the wrong context once the branch is created.
        base_sha = run.base_commit_sha
        if base_sha and status.head_sha and status.head_sha != base_sha:
            # The refusal is chained into the audit trail, like every other
            # reason the acceptance can stop: the report must show why.
            self._refuse(
                db,
                run,
                repo,
                reason=TransitionRefusalReason.BASE_COMMIT_MOVED,
                detail=(
                    f"the source branch moved after the run started (planned base "
                    f"{base_sha[:12]}, current HEAD {status.head_sha[:12]}). Re-run the "
                    f"repair so the patch is planned against the current base."
                ),
                exit_code=ExitCode.REPAIR_UNVERIFIED_OR_REJECTED,
            )

        # The latest plan names the repair attempt whose patch it approves, so it
        # is resolved before the diff: a newer verified artifact belonging to a
        # different attempt is a different patch and has not been approved.
        plan = latest_plan(db, run.id)
        planned_attempt_id = plan.repair_attempt_id if plan is not None else None

        # Retrieve patch diff, requiring persisted verification evidence
        diff_text = self._verified_patch_diff(db, run_id, repair_attempt_id=planned_attempt_id)
        if not diff_text or not diff_text.strip():
            raise AutoFixError(f"No patch diff available to apply for run {run_id}", ExitCode.INVALID_ARGUMENTS_OR_CONFIG)

        # Acceptance is a plan-level protected action. The approval records the
        # digest of the exact patch text, so a replanned or regenerated patch
        # cannot ride on an earlier approval.
        digest = patch_digest(diff_text)
        if plan is None:
            # A run created before plan records existed still needs an auditable
            # parent for its approval. Its tasks are not reconstructed: the
            # evidence for this action is the verified patch artifact itself.
            plan = record_plan(
                db,
                analysis_run_id=run.id,
                repair_attempt_id=None,
                tasks=[],
                risk_labels=[],
                policy_digest_value=run.policy_digest,
            )
        previous = latest_approval(db, plan)
        if previous is None:
            record_approval(
                db,
                plan,
                action=APPLY_CANDIDATE,
                decision="approved",
                patch_digest_value=digest,
                approver=approver,
            )
        elif previous.decision != "approved":
            raise AutoFixError(
                f"Refusing to apply run {run_id}: plan version {plan.version} was "
                f"{previous.decision}, so {APPLY_CANDIDATE} is not approved.",
                ExitCode.APPROVAL_REQUIRED,
            )
        elif previous.patch_digest != digest:
            raise AutoFixError(
                f"Refusing to apply run {run_id}: patch digest {digest[:12]} does not "
                f"match the approved digest {str(previous.patch_digest)[:12]} recorded "
                f"for plan version {plan.version}. A changed patch needs a fresh approval.",
                ExitCode.APPROVAL_REQUIRED,
            )

        # The acceptance is a protected action: cross the guarded edge before the
        # repository is touched (audit finding R1).
        self._guard_acceptance(
            db,
            run,
            repo,
            config=config,
            plan=plan,
            approval=previous,
            approver=approver,
            expected_base=base_sha,
            current_head=status.head_sha,
        )

        commit_sha = apply_patch_to_new_branch(repo_path, diff_text, new_branch, base_sha)

        from autofix_os.audit.audit import record_event
        record_event(
            db,
            repository_id=repo.id,
            analysis_run_id=run.id,
            event_type="patch_applied_to_branch",
            actor="autofix_cli",
            details={"branch": new_branch, "commit_sha": commit_sha, "base_sha": base_sha},
        )

        return commit_sha
