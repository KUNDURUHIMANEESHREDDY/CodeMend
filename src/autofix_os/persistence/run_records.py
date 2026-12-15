"""Append-mostly run records: plans, approvals and executed commands (spec 14.1).

Three tables make a run auditable after the fact: what was planned, who
approved which exact patch, and every subprocess that actually executed. The
writing rules live here so the callers (repair service, apply service, CLI)
cannot drift apart:

* a replan **adds** a ``plans`` row with ``version + 1`` and never touches the
  previous one, so a failed plan survives the replan that replaced it;
* an approval stores the digest of the exact patch text it covers, using the
  same ``compute_sha256`` helper the verification engine uses for patch
  integrity, so a later patch cannot ride on an earlier approval;
* a command stores the normalized argv as a JSON **list** (never a shell
  string) plus a bounded, redacted excerpt of its output.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from autofix_os.artifacts.registry import compute_sha256
from autofix_os.db.models import Approval, CommandRecord, Plan
from autofix_os.security.redaction import redact_text

#: Ceiling on a stored command excerpt. Command output is untrusted and
#: unbounded; the audit trail needs enough to explain a verdict, not a full log.
EXCERPT_LIMIT = 2000

#: The one protected action the acceptance path approves.
APPLY_CANDIDATE = "apply_candidate"


def patch_digest(diff_text: str) -> str:
    """SHA-256 of the exact patch text.

    Delegates to the artifact registry's ``compute_sha256`` -- the same helper
    ``VerificationEngine`` uses for patch integrity -- instead of inventing a
    second digest format that could disagree with the verifier.
    """
    return compute_sha256(diff_text)


def bounded_excerpt(text: str, limit: int = EXCERPT_LIMIT) -> str | None:
    """Redact *text* and cut it to *limit* characters.

    Redaction happens before truncation so a secret cut in half at the boundary
    cannot survive as a fragment of itself.
    """
    cleaned = redact_text(text or "").strip()
    if not cleaned:
        return None
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit] + "\n[truncated]"


def _next_plan_version(db: Session, analysis_run_id: str) -> int:
    newest = (
        db.query(func.max(Plan.version))
        .filter(Plan.analysis_run_id == analysis_run_id)
        .scalar()
    )
    return int(newest or 0) + 1


def record_plan(
    db: Session,
    *,
    analysis_run_id: str,
    repair_attempt_id: str | None,
    tasks: Sequence[Any],
    risk_labels: Sequence[str],
    policy_digest_value: str | None,
    approval_state: str = "pending",
    replan_reason: str | None = None,
) -> Plan:
    """Persist a plan version; a replan adds a row instead of overwriting one."""
    plan = Plan(
        analysis_run_id=analysis_run_id,
        repair_attempt_id=repair_attempt_id,
        version=_next_plan_version(db, analysis_run_id),
        tasks=json.dumps(list(tasks), sort_keys=True),
        risk_labels=json.dumps(sorted({str(label) for label in risk_labels})),
        approval_state=approval_state,
        policy_digest=policy_digest_value,
        replan_reason=replan_reason,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def latest_plan(db: Session, analysis_run_id: str) -> Plan | None:
    """The newest plan for a run, or ``None`` when the run never planned."""
    return (
        db.query(Plan)
        .filter(Plan.analysis_run_id == analysis_run_id)
        .order_by(Plan.version.desc(), Plan.created_at.desc())
        .first()
    )


def latest_approval(db: Session, plan: Plan, action: str = APPLY_CANDIDATE) -> Approval | None:
    """The newest human decision recorded against *plan* for *action*."""
    return (
        db.query(Approval)
        .filter(Approval.plan_id == plan.id, Approval.action == action)
        .order_by(Approval.created_at.desc())
        .first()
    )


def record_approval(
    db: Session,
    plan: Plan,
    *,
    action: str,
    decision: str,
    patch_digest_value: str | None,
    approver: str | None = None,
    reason: str | None = None,
) -> Approval:
    """Record one decision and move the plan's ``approval_state`` in one transaction."""
    if decision not in ("approved", "rejected"):
        raise ValueError(f"unsupported approval decision: {decision!r}")
    approval = Approval(
        plan_id=plan.id,
        action=action,
        decision=decision,
        patch_digest=patch_digest_value,
        approver=approver,
        reason=reason,
    )
    plan.approval_state = decision
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return approval


def record_command(
    db: Session,
    *,
    analysis_run_id: str | None,
    repair_attempt_id: str | None = None,
    argv: Sequence[str],
    exit_code: int | None = None,
    timed_out: bool = False,
    duration_seconds: float | None = None,
    timeout_seconds: int | None = None,
    cwd: str | None = None,
    env_profile: str | None = None,
    tool_version: str | None = None,
    stdout: str = "",
    stderr: str = "",
    artifact_ref: str | None = None,
) -> CommandRecord:
    """Record one executed subprocess with argv-as-JSON and a bounded redacted excerpt.

    Scanners and verification checks already have their own tables; this record
    is for the commands those tables do not cover (patch tooling, formatters).
    """
    redacted_argv = [redact_text(str(argument)) for argument in argv]
    if not redacted_argv:
        raise ValueError("a command record needs a non-empty argv")
    status = "timeout" if timed_out else ("completed" if exit_code == 0 else "failed")
    record = CommandRecord(
        analysis_run_id=analysis_run_id,
        repair_attempt_id=repair_attempt_id,
        argv=json.dumps(redacted_argv),
        executable=redacted_argv[0],
        tool_version=tool_version,
        env_profile=env_profile,
        cwd=cwd,
        duration_seconds=duration_seconds,
        exit_code=exit_code,
        status=status,
        timeout_seconds=timeout_seconds,
        artifact_ref=artifact_ref,
        excerpt=bounded_excerpt(f"{stdout}\n{stderr}".strip()),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record
