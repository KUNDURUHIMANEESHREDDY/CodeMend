"""SQLAlchemy ORM models for CodeMend core entities."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _uuid() -> str:
    return str(uuid.uuid4())


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)  # local | github
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_location: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    default_branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    organization_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )

    analysis_runs: Mapped[list[AnalysisRun]] = relationship(back_populates="repository", cascade="all, delete-orphan")
    findings: Mapped[list[Finding]] = relationship(back_populates="repository", cascade="all, delete-orphan")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="repository", cascade="all, delete-orphan")


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    base_commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    scanner_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    environment_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Which declared support matrix the run was executed under (Phase 2).
    matrix_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: SHA-256 of the effective, secrets-redacted policy this run executed under
    #: (spec 14.1 "runs: ... policy digest"). Computed once at run creation, so a
    #: report can be tied to the exact configuration that produced it.
    policy_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="analysis_runs")
    findings: Mapped[list[Finding]] = relationship(back_populates="analysis_run")
    repair_attempts: Mapped[list[RepairAttempt]] = relationship(back_populates="analysis_run")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="analysis_run")
    scanner_executions: Mapped[list[ScannerExecution]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )
    plans: Mapped[list[Plan]] = relationship(back_populates="analysis_run", cascade="all, delete-orphan")
    commands: Mapped[list[CommandRecord]] = relationship(
        back_populates="analysis_run", cascade="all, delete-orphan"
    )


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    #: Normalized rule family used for cross-scanner grouping (Phase 2).
    rule_family: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # critical/high/medium/low/info
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)  # high/medium/low
    exploitability: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="discovered")
    file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    start_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_column: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_column: Mapped[int | None] = mapped_column(Integer, nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(512), nullable=True)
    remediation: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_scanner: Mapped[str] = mapped_column(String(64), nullable=False)
    source_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON (redacted)
    scanner_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: How many independent scanner observations were grouped into this finding.
    sources_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    repository: Mapped[Repository] = relationship(back_populates="findings")
    analysis_run: Mapped[AnalysisRun | None] = relationship(back_populates="findings")
    repair_attempts: Mapped[list[RepairAttempt]] = relationship(back_populates="finding", cascade="all, delete-orphan")
    evidence: Mapped[list[FindingEvidence]] = relationship(
        back_populates="finding", cascade="all, delete-orphan"
    )


class FindingEvidence(Base):
    """One stored observation backing a finding (spec section 5.3 provenance).

    De-duplication groups findings by fingerprint, but every underlying scanner
    observation keeps its own row here, pointing at the artifact that holds the
    raw (redacted) tool output and the checksum that proves it was not altered.
    """

    __tablename__ = "finding_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    scanner_name: Mapped[str] = mapped_column(String(64), nullable=False)
    scanner_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: Identifier of the artifact holding the raw tool output for this observation.
    artifact_id: Mapped[str | None] = mapped_column(
        ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    artifact_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: JSON locator ({path, line, json_pointer}) into the raw artifact.
    locator: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Redacted excerpt of the evidence (never a live secret).
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: JSON payload as reported by the scanner (redacted before storage).
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    finding: Mapped[Finding] = relationship(back_populates="evidence")


class RepairAttempt(Base):
    __tablename__ = "repair_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repair_task_id: Mapped[str | None] = mapped_column(ForeignKey("repair_tasks.id", ondelete="CASCADE"), nullable=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    base_commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    work_branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="diagnosing")
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    diagnosis: Mapped[str | None] = mapped_column(Text, nullable=True)
    plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    finding: Mapped[Finding] = relationship(back_populates="repair_attempts")
    repair_task: Mapped[RepairTask | None] = relationship(back_populates="repair_attempts")
    analysis_run: Mapped[AnalysisRun | None] = relationship(back_populates="repair_attempts")
    patches: Mapped[list[Patch]] = relationship(back_populates="repair_attempt", cascade="all, delete-orphan")
    verification_checks: Mapped[list[VerificationCheck]] = relationship(back_populates="repair_attempt", cascade="all, delete-orphan")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="repair_attempt")


class Patch(Base):
    __tablename__ = "patches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repair_attempt_id: Mapped[str] = mapped_column(ForeignKey("repair_attempts.id", ondelete="CASCADE"), nullable=False)
    diff: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_files: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    validation_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resulting_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rollback_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    repair_attempt: Mapped[RepairAttempt] = relationship(back_populates="patches")


class VerificationCheck(Base):
    __tablename__ = "verification_checks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repair_attempt_id: Mapped[str] = mapped_column(ForeignKey("repair_attempts.id", ondelete="CASCADE"), nullable=False)
    check_type: Mapped[str] = mapped_column(String(64), nullable=False)
    command_or_rule: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="skipped")  # passed/failed/skipped/inconclusive
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The type is named explicitly: SQLAlchemy 2.1 infers Double() for a bare
    # Mapped[float], which then disagrees with the Float() column the initial
    # migration created, and alembic's schema comparison reports the drift.
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Spec 14.1 (``verification_results``): the same check's result against the
    #: pristine base tree, and against the candidate patch. Storing both is what
    #: makes "pre-existing failure" distinguishable from "candidate regression"
    #: after the fact, not just in the verdict.
    baseline_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    candidate_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    repair_attempt: Mapped[RepairAttempt] = relationship(back_populates="verification_checks")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    repair_attempt_id: Mapped[str | None] = mapped_column(ForeignKey("repair_attempts.id", ondelete="SET NULL"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    #: Tamper-evident chain over (prev_hash, this row's content). ``prev_hash`` is
    #: the previous event's ``entry_hash`` for the same repository, or 64 zeros for
    #: the first event. Editing or deleting a row breaks every later hash.
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    repository: Mapped[Repository] = relationship(back_populates="audit_events")
    analysis_run: Mapped[AnalysisRun | None] = relationship(back_populates="audit_events")
    repair_attempt: Mapped[RepairAttempt | None] = relationship(back_populates="audit_events")

# ---------------------------------------------------------------------------
# Production entities (orgs, users, auth, scanner executions, repair tasks, etc.)
# ---------------------------------------------------------------------------


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    policy_profile: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    subject: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class Membership(Base):
    __tablename__ = "memberships"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class CredentialRef(Base):
    __tablename__ = "credential_refs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    secret_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    permissions: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ScannerExecution(Base):
    __tablename__ = "scanner_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False)
    scanner_name: Mapped[str] = mapped_column(String(64), nullable=False)
    scanner_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: argv actually executed, redacted before storage.
    command_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Artifact row holding the raw (redacted) tool output for this execution.
    artifact_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw_output_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: JSON list of declared capabilities, so the report can state what ran.
    capabilities: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_network: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    findings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: Why the scanner did not run, or how it failed.
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="scanner_executions")


class RepairTask(Base):
    __tablename__ = "repair_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repair_task_id: Mapped[str | None] = mapped_column(ForeignKey("repair_tasks.id", ondelete="CASCADE"), nullable=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), nullable=False)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    base_commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    current_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempt_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    outcome_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    repair_attempts: Mapped[list[RepairAttempt]] = relationship(back_populates="repair_task", cascade="all, delete-orphan")


class PatchArtifact(Base):
    __tablename__ = "patch_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    repair_attempt_id: Mapped[str] = mapped_column(ForeignKey("repair_attempts.id", ondelete="CASCADE"), nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    changed_files: Mapped[str | None] = mapped_column(Text, nullable=True)
    diff_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    base_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resulting_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    processing_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    result_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True)
    repair_attempt_id: Mapped[str | None] = mapped_column(ForeignKey("repair_attempts.id", ondelete="SET NULL"), nullable=True)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    redaction_state: Mapped[str] = mapped_column(String(32), nullable=False, default="redacted")
    retention_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

# ---------------------------------------------------------------------------
# Run-level plan / approval / command records (spec 14.1)
#
# These three tables are what makes a run auditable after the fact: what was
# planned, who approved what, and every command that actually executed. They are
# deliberately append-mostly -- a replan adds a new ``plans`` row instead of
# overwriting the previous one, so a failed plan is never erased.
# ---------------------------------------------------------------------------

class Plan(Base):
    """A versioned repair plan for a run (spec 14.1 ``plans``)."""

    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The attempt this plan belongs to, when the plan is finding-scoped.
    repair_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("repair_attempts.id", ondelete="SET NULL"), nullable=True
    )
    #: 1 for the first plan; incremented on every REPLAN so earlier plans survive.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: JSON list of planned tasks with their risk labels.
    tasks: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: JSON list of risk labels (e.g. ["R1", "R2"]) for the planned work.
    risk_labels: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: pending | approved | rejected | approved_with_changes | not_required
    approval_state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    #: Digest of the policy the plan was produced under.
    policy_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Why this plan replaced the previous one, when it did.
    replan_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="plans")
    approvals: Mapped[list[Approval]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )

class Approval(Base):
    """One human decision on one plan (spec 14.1 ``approvals``)."""

    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The protected action being approved, e.g. "apply_candidate", "publish_pr".
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Who approved. Optional: a local single-user run may have no identity.
    approver: Mapped[str | None] = mapped_column(String(128), nullable=True)
    #: approved | rejected
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Digest of the exact patch that was approved, so a later patch cannot ride
    #: on an earlier approval.
    patch_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    plan: Mapped[Plan] = relationship(back_populates="approvals")

class CommandRecord(Base):
    """One executed subprocess, recorded for the audit trail (spec 14.1 ``commands``)."""

    __tablename__ = "commands"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    analysis_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    repair_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("repair_attempts.id", ondelete="SET NULL"), nullable=True
    )
    #: Normalized argv as a JSON list. Never a shell string: the record exists so
    #: the exact argument vector can be re-read, not re-interpreted.
    argv: Mapped[str] = mapped_column(Text, nullable=False)
    executable: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tool_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Which environment profile the child ran with (e.g. "allowlisted-scanner").
    env_profile: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cwd: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: completed | failed | timeout | refused
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Artifact row holding the bounded, redacted output.
    artifact_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    #: Short redacted excerpt, when an artifact is overkill.
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    analysis_run: Mapped[AnalysisRun | None] = relationship(back_populates="commands")
