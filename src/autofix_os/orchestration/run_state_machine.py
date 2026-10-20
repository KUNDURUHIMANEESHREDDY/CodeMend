"""Run-level lifecycle state machine (spec section 6).

The existing :mod:`autofix_os.orchestration.state_machine` governs a single
*finding* through queued -> diagnosing -> planned -> patching -> verifying.
This module governs the *run* -- the whole repair lifecycle the proposal
describes -- and is deliberately separate: the finding machine is untouched.

Two rules from the proposal are enforced here:

* an illegal transition raises instead of silently proceeding;
* every legal edge carries a declarative guard (actor roles, operating modes,
  and the evidence that must be re-verified at the instant of the transition)
  in :data:`EDGE_GUARDS`. Passing a :class:`TransitionContext` enforces it and
  chains a refusal into the audit log; omitting it keeps the old adjacency-only
  behaviour for callers that have not been wired to the guards yet.
* ``REPLAN`` never erases an earlier failure. ``replan`` is only reachable
  from a verification failure, and the tracker keeps every previous state so
  a replan can be shown to have preserved the failure that caused it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only, no runtime import
    from autofix_os.config.schema import AutoFixConfig

logger = logging.getLogger(__name__)

#: Audit event type appended when a transition is refused.
RUN_TRANSITION_REFUSED = "run_transition_refused"


class RunState(StrEnum):
    """The run-level states named in the proposal."""

    CREATED = "created"
    PRECHECK = "precheck"
    DISCOVER = "discover"
    BASELINE_SCAN = "baseline_scan"
    TRIAGE = "triage"
    PLAN = "plan"
    APPROVAL_REQUIRED = "approval_required"
    APPLY_CANDIDATE = "apply_candidate"
    VERIFY = "verify"
    ACCEPTED_CANDIDATE = "accepted_candidate"
    REJECTED = "rejected"
    REPLAN = "replan"
    REPORT = "report"
    COMPLETE = "complete"
    FAILED = "failed"


#: The legal transitions. Anything not listed is rejected.
VALID_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.CREATED: frozenset({RunState.PRECHECK, RunState.FAILED}),
    RunState.PRECHECK: frozenset({RunState.DISCOVER, RunState.FAILED}),
    RunState.DISCOVER: frozenset({RunState.BASELINE_SCAN, RunState.FAILED}),
    RunState.BASELINE_SCAN: frozenset({RunState.TRIAGE, RunState.FAILED}),
    RunState.TRIAGE: frozenset({RunState.PLAN, RunState.FAILED}),
    RunState.PLAN: frozenset({RunState.APPROVAL_REQUIRED, RunState.APPLY_CANDIDATE, RunState.FAILED}),
    RunState.APPROVAL_REQUIRED: frozenset({RunState.APPLY_CANDIDATE, RunState.FAILED}),
    RunState.APPLY_CANDIDATE: frozenset({RunState.VERIFY, RunState.REPLAN, RunState.FAILED}),
    RunState.VERIFY: frozenset(
        {
            RunState.ACCEPTED_CANDIDATE,
            RunState.REJECTED,
            RunState.REPLAN,
            RunState.FAILED,
        }
    ),
    RunState.REJECTED: frozenset({RunState.REPORT, RunState.REPLAN, RunState.FAILED}),
    RunState.REPLAN: frozenset({RunState.PLAN, RunState.FAILED}),
    RunState.ACCEPTED_CANDIDATE: frozenset({RunState.REPORT}),
    RunState.REPORT: frozenset({RunState.COMPLETE, RunState.FAILED}),
    RunState.COMPLETE: frozenset(),
    RunState.FAILED: frozenset(),
}

#: Actor roles that may drive a run. ``operator`` is the human who approves and
#: applies; ``agent`` is the automated repair loop; ``system`` is an internal
#: path such as cancellation or cleanup. Roles are named per edge below.
AGENT = "agent"
OPERATOR = "operator"
SYSTEM = "system"

#: Operating modes from RepoFixOS section 3.
MODE_AUDIT = "audit"
MODE_ASSIST = "assist"
MODE_SAFE_AUTO = "safe-auto"
MODE_SECURITY = "security"

ALL_MODES: frozenset[str] = frozenset({MODE_AUDIT, MODE_ASSIST, MODE_SAFE_AUTO, MODE_SECURITY})
#: Modes that may write a candidate patch; ``audit`` never applies anything.
EXECUTION_MODES: frozenset[str] = frozenset({MODE_ASSIST, MODE_SAFE_AUTO, MODE_SECURITY})
#: Modes that may apply without a per-run human approval; ``assist`` must go
#: through APPROVAL_REQUIRED instead.
AUTONOMOUS_MODES: frozenset[str] = frozenset({MODE_SAFE_AUTO, MODE_SECURITY})


def _short(value: str | None) -> str:
    return (value or "")[:12] or "<none>"


class Precondition(StrEnum):
    """Evidence that must be re-verified at the instant an edge is crossed."""

    POLICY = "policy"
    SANDBOX = "sandbox"
    BASE_COMMIT = "base_commit"
    APPROVAL = "approval"


@dataclass(frozen=True)
class EdgeGuard:
    """Who may cross one lifecycle edge, in which mode, and what to re-check."""

    roles: frozenset[str]
    modes: frozenset[str]
    preconditions: frozenset[Precondition] = frozenset()


_AGENT_ONLY = frozenset({AGENT})
_HUMAN_ONLY = frozenset({OPERATOR})
_ANY_ROLE = frozenset({AGENT, OPERATOR, SYSTEM})

#: A pipeline step any agent may take in any mode (no protected action yet).
_STEP = EdgeGuard(_AGENT_ONLY, ALL_MODES)
#: Unrecoverable failure: every role and mode may record it, so failure is never
#: blocked by a guard (fail closed means "stop", never "stay in a live state").
_FAIL = EdgeGuard(_ANY_ROLE, ALL_MODES)
#: Agent-driven candidate patch: it is built in a disposable worktree and
#: never touches the operator's branch, so no per-run human approval is needed
#: here -- but only with fresh policy, sandbox, and base-commit evidence.
_APPLY = EdgeGuard(
    _AGENT_ONLY,
    EXECUTION_MODES,
    frozenset({Precondition.POLICY, Precondition.SANDBOX, Precondition.BASE_COMMIT}),
)
#: The gated edge: the operator who approved, with the approval's policy digest
#: and base commit still matching the live values, and a usable sandbox.
_APPROVED_APPLY = EdgeGuard(
    _HUMAN_ONLY,
    EXECUTION_MODES,
    frozenset(
        {
            Precondition.POLICY,
            Precondition.APPROVAL,
            Precondition.SANDBOX,
            Precondition.BASE_COMMIT,
        }
    ),
)
#: Crossing into verification executes repository code in the sandbox.
_EXECUTE = EdgeGuard(
    _AGENT_ONLY,
    EXECUTION_MODES,
    frozenset({Precondition.SANDBOX, Precondition.BASE_COMMIT}),
)
#: Post-execution bookkeeping (reject/replan); no new side effect, but only an
#: execution mode can be there in the first place.
_EXEC_STEP = EdgeGuard(_AGENT_ONLY, EXECUTION_MODES)
#: Accepting a candidate is a protected action: the policy must still be current.
_ACCEPT = EdgeGuard(
    _AGENT_ONLY,
    EXECUTION_MODES,
    frozenset({Precondition.POLICY, Precondition.BASE_COMMIT}),
)

#: Declarative guard table: one entry for every legal edge in
#: :data:`VALID_TRANSITIONS`. Missing entries are a programming error caught at
#: import time, so a newly added edge cannot be walked without naming its actors.
EDGE_GUARDS: dict[tuple[RunState, RunState], EdgeGuard] = {
    (RunState.CREATED, RunState.PRECHECK): _STEP,
    (RunState.CREATED, RunState.FAILED): _FAIL,
    (RunState.PRECHECK, RunState.DISCOVER): _STEP,
    (RunState.PRECHECK, RunState.FAILED): _FAIL,
    (RunState.DISCOVER, RunState.BASELINE_SCAN): _STEP,
    (RunState.DISCOVER, RunState.FAILED): _FAIL,
    (RunState.BASELINE_SCAN, RunState.TRIAGE): _STEP,
    (RunState.BASELINE_SCAN, RunState.FAILED): _FAIL,
    (RunState.TRIAGE, RunState.PLAN): _STEP,
    (RunState.TRIAGE, RunState.FAILED): _FAIL,
    (RunState.PLAN, RunState.APPROVAL_REQUIRED): _STEP,
    (RunState.PLAN, RunState.APPLY_CANDIDATE): _APPLY,
    (RunState.PLAN, RunState.FAILED): _FAIL,
    (RunState.APPROVAL_REQUIRED, RunState.APPLY_CANDIDATE): _APPROVED_APPLY,
    (RunState.APPROVAL_REQUIRED, RunState.FAILED): _FAIL,
    (RunState.APPLY_CANDIDATE, RunState.VERIFY): _EXECUTE,
    (RunState.APPLY_CANDIDATE, RunState.REPLAN): _EXEC_STEP,
    (RunState.APPLY_CANDIDATE, RunState.FAILED): _FAIL,
    (RunState.VERIFY, RunState.ACCEPTED_CANDIDATE): _ACCEPT,
    (RunState.VERIFY, RunState.REJECTED): _EXEC_STEP,
    (RunState.VERIFY, RunState.REPLAN): _EXEC_STEP,
    (RunState.VERIFY, RunState.FAILED): _FAIL,
    (RunState.REJECTED, RunState.REPORT): _EXEC_STEP,
    (RunState.REJECTED, RunState.REPLAN): _EXEC_STEP,
    (RunState.REJECTED, RunState.FAILED): _FAIL,
    (RunState.REPLAN, RunState.PLAN): _EXEC_STEP,
    (RunState.REPLAN, RunState.FAILED): _FAIL,
    (RunState.ACCEPTED_CANDIDATE, RunState.REPORT): _STEP,
    (RunState.REPORT, RunState.COMPLETE): _STEP,
    (RunState.REPORT, RunState.FAILED): _FAIL,
}


def _require_complete_guard_table() -> None:
    """Fail at import time if an edge has no guard, or a guard has no edge."""
    legal = {(src, dst) for src, targets in VALID_TRANSITIONS.items() for dst in targets}
    declared = set(EDGE_GUARDS)
    missing = sorted(f"{src.value}->{dst.value}" for src, dst in legal - declared)
    extra = sorted(f"{src.value}->{dst.value}" for src, dst in declared - legal)
    if missing or extra:
        raise RuntimeError(
            "run transition guard table is out of sync with VALID_TRANSITIONS: "
            f"unguarded={missing} undeclared={extra}"
        )


_require_complete_guard_table()


def _legal_edge(current: RunState, target: RunState) -> bool:
    return target in VALID_TRANSITIONS.get(current, frozenset())


class InvalidRunTransition(ValueError):
    """Raised when a run is asked to make a transition the machine forbids."""


class TransitionRefusalReason(StrEnum):
    """Why a transition was refused; recorded on the error and in the audit chain."""

    ILLEGAL_EDGE = "illegal_edge"
    ROLE_NOT_ALLOWED = "role_not_allowed"
    MODE_NOT_ALLOWED = "mode_not_allowed"
    MISSING_EVIDENCE = "missing_evidence"
    MISSING_APPROVAL = "missing_approval"
    ACTOR_NOT_APPROVER = "actor_not_approver"
    POLICY_CHANGED = "policy_changed"
    SANDBOX_UNAVAILABLE = "sandbox_unavailable"
    BASE_COMMIT_MOVED = "base_commit_moved"


class RunTransitionRefused(InvalidRunTransition):
    """A refused guarded transition, carrying a typed reason and its evidence."""

    def __init__(
        self,
        current: RunState,
        target: RunState,
        reason: TransitionRefusalReason,
        detail: str,
    ) -> None:
        self.current = current
        self.target = target
        self.reason = reason
        self.detail = detail
        super().__init__(
            f"run transition refused: {current.value} -> {target.value} "
            f"[{reason.value}] {detail}"
        )


@dataclass(frozen=True)
class Approval:
    """The human approval that unlocks ``APPROVAL_REQUIRED -> APPLY_CANDIDATE``.

    ``policy_digest`` and ``base_commit`` are captured at approval time; the
    gated edge compares them with the live values instead of trusting the run.
    """

    approver: str
    policy_digest: str
    base_commit: str


@dataclass(frozen=True)
class TransitionContext:
    """Actor, mode, and freshly re-verified evidence for one transition.

    Nothing here is cached run state: build it from the live policy, sandbox
    probe, and Git HEAD at the instant the edge is crossed (see
    :meth:`from_config`). ``db`` plus ``repository_id`` point at the audit
    chain; when present, a refusal is appended to it in the caller's
    transaction.
    """

    actor: str
    role: str
    mode: str
    policy_digest: str | None = None
    policy_version: str | None = None
    policy_summary: str | None = None
    sandbox_available: bool | None = None
    base_commit: str | None = None
    expected_base_commit: str | None = None
    approval: Approval | None = None
    db: Any = None
    repository_id: str | None = None
    analysis_run_id: str | None = None

    @classmethod
    def from_config(
        cls,
        config: AutoFixConfig,
        *,
        actor: str,
        role: str,
        mode: str,
        base_commit: str,
        expected_base_commit: str | None = None,
        approval: Approval | None = None,
        db: Any = None,
        repository_id: str | None = None,
        analysis_run_id: str | None = None,
    ) -> TransitionContext:
        """Capture the policy digest/summary and sandbox availability *now*."""
        from autofix_os.policy.policy import policy_digest

        return cls(
            actor=actor,
            role=role,
            mode=mode,
            policy_digest=policy_digest(config),
            policy_version=str(config.schema_version),
            policy_summary=policy_summary(config),
            sandbox_available=probe_repair_sandbox(config),
            base_commit=base_commit,
            expected_base_commit=expected_base_commit,
            approval=approval,
            db=db,
            repository_id=repository_id,
            analysis_run_id=analysis_run_id,
        )


def policy_summary(config: AutoFixConfig) -> str:
    """A short, secret-free description of the effective policy."""
    return (
        f"general.mode={config.general.mode} policy.mode={config.policy.mode} "
        f"risk_tiers={','.join(sorted(config.policy.risk_tier_allowlist))} "
        f"accept_repairs={config.approval.accept_repairs}"
    )


def probe_repair_sandbox(config: AutoFixConfig) -> bool:
    """Whether the configured repair sandbox is usable right now (fail closed).

    Delegates to :func:`autofix_os.sandbox.preflight.require_repair_sandbox`
    instead of re-implementing the probe: the documented ``process`` opt-in
    counts as available; anything else needs a real container runtime.
    """
    from autofix_os.domain.errors import SandboxError
    from autofix_os.sandbox.preflight import require_repair_sandbox

    try:
        require_repair_sandbox(config)
    except SandboxError:
        return False
    return True


def _refusal(
    current: RunState,
    target: RunState,
    context: TransitionContext,
) -> tuple[TransitionRefusalReason, str] | None:
    """The first reason this edge may not be crossed, or ``None``."""
    guard = EDGE_GUARDS.get((current, target))
    if guard is None or not _legal_edge(current, target):
        return (
            TransitionRefusalReason.ILLEGAL_EDGE,
            f"{current.value} -> {target.value} is not a legal run transition",
        )
    if context.role not in guard.roles:
        return (
            TransitionRefusalReason.ROLE_NOT_ALLOWED,
            f"role {context.role!r} may not cross {current.value} -> {target.value} "
            f"(allowed: {', '.join(sorted(guard.roles))})",
        )
    if context.mode not in guard.modes:
        return (
            TransitionRefusalReason.MODE_NOT_ALLOWED,
            f"mode {context.mode!r} may not cross {current.value} -> {target.value} "
            f"(allowed: {', '.join(sorted(guard.modes))})",
        )
    if Precondition.POLICY in guard.preconditions:
        missing = [
            name
            for name, value in (
                ("policy_digest", context.policy_digest),
                ("policy_version", context.policy_version),
                ("policy_summary", context.policy_summary),
            )
            if not value
        ]
        if missing:
            return (
                TransitionRefusalReason.MISSING_EVIDENCE,
                f"policy evidence missing: {', '.join(missing)}",
            )
        approval = context.approval
        if approval is not None and approval.policy_digest != context.policy_digest:
            return (
                TransitionRefusalReason.POLICY_CHANGED,
                "policy digest changed since approval: "
                f"approved {_short(approval.policy_digest)}, now {_short(context.policy_digest)}",
            )
    if Precondition.APPROVAL in guard.preconditions:
        approval = context.approval
        if approval is None:
            return (TransitionRefusalReason.MISSING_APPROVAL, "no approval record is attached")
        if not approval.approver or approval.approver != context.actor:
            return (
                TransitionRefusalReason.ACTOR_NOT_APPROVER,
                f"actor {context.actor!r} is not the approver {approval.approver!r}",
            )
        if not approval.policy_digest or not approval.base_commit:
            return (
                TransitionRefusalReason.MISSING_EVIDENCE,
                "the approval record has no policy digest or base commit",
            )
    if Precondition.SANDBOX in guard.preconditions:
        if context.sandbox_available is None:
            return (
                TransitionRefusalReason.MISSING_EVIDENCE,
                "sandbox availability was not established for this transition",
            )
        if not context.sandbox_available:
            return (
                TransitionRefusalReason.SANDBOX_UNAVAILABLE,
                "the configured sandbox runtime is not usable",
            )
    if Precondition.BASE_COMMIT in guard.preconditions:
        if not context.base_commit:
            return (
                TransitionRefusalReason.MISSING_EVIDENCE,
                "the current base commit was not supplied",
            )
        if context.expected_base_commit and context.base_commit != context.expected_base_commit:
            return (
                TransitionRefusalReason.BASE_COMMIT_MOVED,
                f"base commit moved from {_short(context.expected_base_commit)} "
                f"to {_short(context.base_commit)}",
            )
        approval = context.approval
        if approval is not None and approval.base_commit != context.base_commit:
            return (
                TransitionRefusalReason.BASE_COMMIT_MOVED,
                "base commit moved since approval: "
                f"approved {_short(approval.base_commit)}, now {_short(context.base_commit)}",
            )
    return None


def can_transition(
    current: RunState,
    target: RunState,
    *,
    context: TransitionContext | None = None,
) -> bool:
    """True when ``current -> target`` is legal, and permitted when a context is given."""
    if not _legal_edge(current, target):
        return False
    return context is None or _refusal(current, target, context) is None


def transition(
    current: RunState,
    target: RunState,
    *,
    context: TransitionContext | None = None,
) -> RunState:
    """Return *target* when the edge may be crossed, otherwise raise.

    Without ``context`` only adjacency is checked, so every existing caller is
    unchanged. With a context every guard in :data:`EDGE_GUARDS` is enforced; a
    refusal raises :class:`RunTransitionRefused` and, when the context carries a
    session, appends ``run_transition_refused`` to the audit chain. The caller
    owns the transaction: the event is flushed, not committed.
    """
    if context is None:
        if not _legal_edge(current, target):
            raise InvalidRunTransition(f"invalid run transition: {current} -> {target}")
        return target
    refusal = _refusal(current, target, context)
    if refusal is not None:
        reason, detail = refusal
        _record_refusal(current, target, context, reason, detail)
        raise RunTransitionRefused(current, target, reason, detail)
    return target


def _record_refusal(
    current: RunState,
    target: RunState,
    context: TransitionContext,
    reason: TransitionRefusalReason,
    detail: str,
) -> None:
    """Log the refusal, and chain it when an audit sink is attached."""
    logger.warning(
        "run transition refused %s -> %s by %s/%s: %s (%s)",
        current.value,
        target.value,
        context.actor,
        context.role,
        reason.value,
        detail,
    )
    if context.db is None or not context.repository_id:
        return
    from autofix_os.audit.audit import record_event

    record_event(
        context.db,
        context.repository_id,
        RUN_TRANSITION_REFUSED,
        analysis_run_id=context.analysis_run_id,
        actor=context.actor,
        details={
            "from": current.value,
            "to": target.value,
            "reason": reason.value,
            "detail": detail,
            "role": context.role,
            "mode": context.mode,
            "policy_digest": context.policy_digest,
            "policy_version": context.policy_version,
            "approved_policy_digest": (
                context.approval.policy_digest if context.approval is not None else None
            ),
            "base_commit": context.base_commit,
            "expected_base_commit": context.expected_base_commit,
            "approved_base_commit": (
                context.approval.base_commit if context.approval is not None else None
            ),
            "sandbox_available": context.sandbox_available,
        },
    )


class RunStateTracker:
    """Tracks a run's lifecycle and refuses illegal transitions.

    The tracker keeps the full history, so a replan can be shown to have
    preserved the failure that caused it instead of relabelling it as a pass.
    """

    def __init__(
        self,
        state: RunState = RunState.CREATED,
        *,
        context: TransitionContext | None = None,
    ) -> None:
        self.state = state
        self.history: list[RunState] = [state]
        self.context = context

    def advance(
        self,
        target: RunState,
        *,
        context: TransitionContext | None = None,
    ) -> RunState:
        """Move to *target*, raising on an illegal or refused transition.

        The tracker's own context is used unless one is passed here; with
        neither, only adjacency is checked (the historical behaviour).
        """
        self.state = transition(self.state, target, context=context or self.context)
        self.history.append(self.state)
        return self.state

    @classmethod
    def resume(
        cls,
        prior: Sequence[RunState],
        *,
        context: TransitionContext | None = None,
    ) -> RunStateTracker:
        """Continue a walk that another flow already recorded.

        The scan flow records ``created -> precheck -> discover ->
        baseline_scan``; the repair flow continues that walk at ``triage``
        instead of replaying stages it did not perform. A run with no recorded
        scan walk simply starts at ``triage``.
        """
        if prior and prior[-1] is RunState.BASELINE_SCAN:
            tracker = cls(RunState.BASELINE_SCAN, context=context)
            tracker.history = list(prior)
            tracker.advance(RunState.TRIAGE)
            return tracker
        return cls(RunState.TRIAGE, context=context)

    @property
    def replan_count(self) -> int:
        """How many times this run was replanned."""
        return sum(1 for state in self.history if state is RunState.REPLAN)

    def preserved_failures(self) -> list[RunState]:
        """The states visited before the current one, oldest first.

        A replan does not erase these: the proposal requires earlier failures
        to survive a replan rather than be relabelled as passes.
        """
        return list(self.history[:-1])

    @property
    def state_history(self) -> list[str]:
        """The walk as plain strings, for a result document or a JSON column."""

        return [state.value for state in self.history]


#: How a terminal tracker state maps onto the coarse ``analysis_runs.status``.
#:
#: ``analysis_runs.status`` describes the *analysis* run (``running`` /
#: ``completed`` / ``incomplete`` / ``failed``); the repair walk is much finer
#: grained. Only a completed and accepted candidate claims the run succeeded.
#: A rejection or a replan deliberately leaves the coarse status alone: the scan
#: did complete, and the durable record of the failed plan is the earlier
#: ``plans`` row plus this tracker's history -- not a relabelled run status.
RUN_STATUS_BY_TERMINAL_STATE: dict[RunState, str] = {
    RunState.ACCEPTED_CANDIDATE: "completed",
    RunState.COMPLETE: "completed",
}


#: Audit event type carrying a run's state history.
RUN_STATE_HISTORY = "run_state_history"


def recorded_states(db: Any, run_id: str) -> list[RunState]:
    """The states already recorded for *run_id*, oldest first.

    The newest ``run_state_history`` event carries the whole walk so far, so
    it is the one that answers "where did this run get to". A run that never
    recorded a walk yields an empty list.
    """
    from autofix_os.db.models import AuditEvent

    row = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.analysis_run_id == run_id,
            AuditEvent.event_type == RUN_STATE_HISTORY,
        )
        .order_by(AuditEvent.timestamp.desc(), AuditEvent.id.desc())
        .first()
    )
    if row is None or not row.details:
        return []
    try:
        values = json.loads(row.details).get("state_history", [])
    except (TypeError, ValueError):
        return []
    states: list[RunState] = []
    for value in values:
        try:
            states.append(RunState(value))
        except ValueError:
            continue
    return states


def persist_run_status(db: Any, run: Any, tracker: RunStateTracker) -> str | None:
    """Persist the tracker's terminal state and its walk, in one transaction.

    The coarse ``analysis_runs.status`` column can only express a few
    outcomes, so the walk itself is written to the audit chain as a
    ``run_state_history`` event. The durable record of what a run did is then
    the states the run *really* performed -- the tracker's own history, never
    a stage the flow skipped -- and it needs no new column, because the audit
    trail already stores it. A rejection therefore keeps the history that
    shows it was rejected instead of being relabelled as a pass.

    Returns the status written, or ``None`` when the walk has not reached a
    state the coarse run column can express (in-flight, rejected, replan).
    ``run`` is duck-typed: any object with a string ``status`` attribute.
    """
    repository_id = getattr(run, "repository_id", None)
    if repository_id:
        from autofix_os.audit.audit import record_event

        record_event(
            db,
            repository_id,
            RUN_STATE_HISTORY,
            analysis_run_id=getattr(run, "id", None),
            actor="autofix_run",
            details={
                "state_history": tracker.state_history,
                "final_state": tracker.state.value,
                "replan_count": tracker.replan_count,
            },
        )

    status = RUN_STATUS_BY_TERMINAL_STATE.get(tracker.state)
    if status is None:
        db.commit()
        return None
    if run.status != status:
        run.status = status
    db.commit()
    return status
