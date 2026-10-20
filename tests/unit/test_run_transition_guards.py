"""R1: the run lifecycle refuses unguarded edges and re-verifies evidence per edge.

The guard table is declarative (one entry per edge) and these tests pin both its
coverage and the four refusals that matter on the critical edge
``APPROVAL_REQUIRED -> APPLY_CANDIDATE``: changed policy digest, a different
actor, an unusable sandbox, and a moved base commit. A legitimately re-approved
run must then resume. Callers that pass no context keep the old behaviour.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from autofix_os.audit.audit import verify_chain
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import AuditEvent, Base, Repository
from autofix_os.orchestration.run_state_machine import (
    AGENT,
    EDGE_GUARDS,
    OPERATOR,
    RUN_TRANSITION_REFUSED,
    VALID_TRANSITIONS,
    Approval,
    InvalidRunTransition,
    RunState,
    RunStateTracker,
    RunTransitionRefused,
    TransitionContext,
    TransitionRefusalReason,
    can_transition,
    transition,
)

DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
BASE = "1" * 40
MOVED = "2" * 40


@pytest.fixture()
def audit_env(tmp_path: Path) -> Iterator[tuple[Session, str]]:
    """A private SQLite session with one repository to chain events onto."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'audit.db').as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, future=True)()
    repository = Repository(
        provider="local",
        display_name="demo",
        canonical_location=str(tmp_path),
    )
    session.add(repository)
    session.flush()
    try:
        yield session, repository.id
    finally:
        session.close()
        engine.dispose()


def _context(db: Session, repository_id: str, **overrides: Any) -> TransitionContext:
    """A fully-evidenced operator context, with per-test overrides."""
    base = TransitionContext(
        actor="alice",
        role=OPERATOR,
        mode="assist",
        policy_digest=DIGEST_A,
        policy_version="1",
        policy_summary="general.mode=assist policy.mode=report risk_tiers=A",
        sandbox_available=True,
        base_commit=BASE,
        expected_base_commit=BASE,
        approval=Approval(approver="alice", policy_digest=DIGEST_A, base_commit=BASE),
        db=db,
        repository_id=repository_id,
    )
    return replace(base, **overrides)


def _refusal(tracker: RunStateTracker, context: TransitionContext) -> RunTransitionRefused:
    with pytest.raises(RunTransitionRefused) as caught:
        tracker.advance(RunState.APPLY_CANDIDATE, context=context)
    return caught.value


def test_every_legal_edge_has_a_guard_and_an_actor_and_mode() -> None:
    edges = {(src, dst) for src, targets in VALID_TRANSITIONS.items() for dst in targets}
    assert set(EDGE_GUARDS) == edges
    for guard in EDGE_GUARDS.values():
        assert guard.roles, "an edge must name the actor roles allowed to cross it"
        assert guard.modes, "an edge must name the operating modes allowed to cross it"


def test_illegal_transition_is_rejected_and_chained_into_the_audit_log(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env

    with pytest.raises(RunTransitionRefused) as caught:
        transition(
            RunState.CREATED,
            RunState.VERIFY,
            context=_context(session, repository_id),
        )

    assert caught.value.reason is TransitionRefusalReason.ILLEGAL_EDGE
    session.commit()
    events = session.query(AuditEvent).filter_by(repository_id=repository_id).all()
    assert [event.event_type for event in events] == [RUN_TRANSITION_REFUSED]
    assert '"reason": "illegal_edge"' in (events[0].details or "")
    assert verify_chain(session, repository_id).ok


def test_no_context_keeps_adjacency_only_behaviour() -> None:
    assert not can_transition(RunState.CREATED, RunState.VERIFY)
    with pytest.raises(InvalidRunTransition) as caught:
        transition(RunState.CREATED, RunState.VERIFY)
    assert not isinstance(caught.value, RunTransitionRefused)

    tracker = RunStateTracker()
    for state in (
        RunState.PRECHECK,
        RunState.DISCOVER,
        RunState.BASELINE_SCAN,
        RunState.TRIAGE,
        RunState.PLAN,
        RunState.APPLY_CANDIDATE,
        RunState.VERIFY,
    ):
        tracker.advance(state)
    assert tracker.state is RunState.VERIFY


def test_gated_edge_requires_the_operator_and_an_approval(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(RunState.APPROVAL_REQUIRED)

    refused = _refusal(tracker, _context(session, repository_id, role=AGENT))
    assert refused.reason is TransitionRefusalReason.ROLE_NOT_ALLOWED

    refused = _refusal(tracker, _context(session, repository_id, approval=None))
    assert refused.reason is TransitionRefusalReason.MISSING_APPROVAL

    # A refusal never moves the run.
    assert tracker.state is RunState.APPROVAL_REQUIRED


def test_changed_policy_digest_blocks_until_the_run_is_reapproved(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(RunState.APPROVAL_REQUIRED)

    refused = _refusal(tracker, _context(session, repository_id, policy_digest=DIGEST_B))
    assert refused.reason is TransitionRefusalReason.POLICY_CHANGED
    assert tracker.state is RunState.APPROVAL_REQUIRED

    reapproved = _context(
        session,
        repository_id,
        policy_digest=DIGEST_B,
        approval=Approval(approver="alice", policy_digest=DIGEST_B, base_commit=BASE),
    )
    assert tracker.advance(RunState.APPLY_CANDIDATE, context=reapproved) is RunState.APPLY_CANDIDATE

    session.commit()
    events = session.query(AuditEvent).filter_by(repository_id=repository_id).all()
    assert [event.event_type for event in events] == [RUN_TRANSITION_REFUSED]
    assert verify_chain(session, repository_id).ok


def test_unavailable_sandbox_blocks_apply(audit_env: tuple[Session, str]) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(RunState.APPROVAL_REQUIRED)

    refused = _refusal(tracker, _context(session, repository_id, sandbox_available=False))
    assert refused.reason is TransitionRefusalReason.SANDBOX_UNAVAILABLE
    assert tracker.state is RunState.APPROVAL_REQUIRED

    refused = _refusal(tracker, _context(session, repository_id, sandbox_available=None))
    assert refused.reason is TransitionRefusalReason.MISSING_EVIDENCE


def test_moved_base_commit_blocks_apply(audit_env: tuple[Session, str]) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(RunState.APPROVAL_REQUIRED)

    refused = _refusal(
        tracker,
        _context(session, repository_id, base_commit=MOVED, expected_base_commit=BASE),
    )
    assert refused.reason is TransitionRefusalReason.BASE_COMMIT_MOVED

    refused = _refusal(
        tracker,
        _context(session, repository_id, base_commit=MOVED, expected_base_commit=MOVED),
    )
    assert refused.reason is TransitionRefusalReason.BASE_COMMIT_MOVED  # approval is stale
    assert tracker.state is RunState.APPROVAL_REQUIRED


def test_an_actor_other_than_the_approver_blocks_apply(audit_env: tuple[Session, str]) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(RunState.APPROVAL_REQUIRED)

    refused = _refusal(tracker, _context(session, repository_id, actor="bob"))
    assert refused.reason is TransitionRefusalReason.ACTOR_NOT_APPROVER


def test_plan_apply_is_a_candidate_edge_not_an_acceptance(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env

    # PLAN -> APPLY_CANDIDATE produces the candidate patch in a disposable
    # worktree; it does not touch the operator's branch, so assist may cross it
    # (RepoFixOS section 3.2). The protected edge is the acceptance, and it
    # belongs to the operator.
    tracker = RunStateTracker(RunState.PLAN)
    assist = _context(session, repository_id, role=AGENT, mode="assist")
    assert tracker.advance(RunState.APPLY_CANDIDATE, context=assist) is RunState.APPLY_CANDIDATE

    acceptance = RunStateTracker(RunState.APPROVAL_REQUIRED)
    refused = _refusal(acceptance, _context(session, repository_id, role=AGENT))
    assert refused.reason is TransitionRefusalReason.ROLE_NOT_ALLOWED


def test_tracker_can_hold_the_context_for_the_whole_walk(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env
    tracker = RunStateTracker(
        RunState.APPROVAL_REQUIRED,
        context=_context(session, repository_id),
    )
    assert tracker.advance(RunState.APPLY_CANDIDATE) is RunState.APPLY_CANDIDATE


def test_can_transition_with_context_is_a_silent_predicate(
    audit_env: tuple[Session, str],
) -> None:
    session, repository_id = audit_env

    assert not can_transition(
        RunState.APPROVAL_REQUIRED,
        RunState.APPLY_CANDIDATE,
        context=_context(session, repository_id, sandbox_available=False),
    )
    assert session.query(AuditEvent).count() == 0


def test_from_config_records_policy_evidence_and_probes_the_sandbox() -> None:
    config = AutoFixConfig()
    config.sandbox.runtime = "process"  # documented trusted-local opt-in, no docker needed

    context = TransitionContext.from_config(
        config,
        actor="alice",
        role=OPERATOR,
        mode="assist",
        base_commit=BASE,
    )

    assert context.policy_digest
    assert context.policy_version == "1"
    assert "policy.mode=" in (context.policy_summary or "")
    assert context.sandbox_available is True
