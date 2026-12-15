"""run policy digest, plans/approvals/commands, audit hash chain

Adds the run-level records spec section 14.1 asks for and that the live flow was
missing: ``runs.policy_digest``, the ``plans`` / ``approvals`` / ``commands``
tables, the baseline-vs-candidate columns on ``verification_checks``, and the
tamper-evident hash-chain columns on ``audit_events``.

All additions are nullable, so this migration is safe against a populated
database: existing rows keep working and simply carry no digest/chain yet.

Revision ID: 7f3a91c2b4d8
Revises: a7c41f0be2d9
Create Date: 2026-10-20 03:05:12.114312

"""
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '7f3a91c2b4d8'
down_revision: Union[str, None] = 'a7c41f0be2d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector() -> Any:
    return sa.inspect(op.get_bind())


def _has_table(name: str) -> bool:
    return bool(_inspector().has_table(name))


def _has_column(table: str, column: str) -> bool:
    return _has_table(table) and any(
        col["name"] == column for col in _inspector().get_columns(table)
    )


def _has_index(table: str, index_name: str) -> bool:
    if not _has_table(table):
        return False
    return any(idx["name"] == index_name for idx in _inspector().get_indexes(table))


def _add_column(table: str, column: sa.Column[Any]) -> None:
    """``ALTER TABLE ... ADD COLUMN`` unless the column already exists."""
    if _has_column(table, column.name):
        return
    op.add_column(table, column)


def _drop_column(table: str, column: str) -> None:
    if _has_column(table, column):
        op.drop_column(table, column)


def _drop_index(index_name: str, table: str) -> None:
    if _has_index(table, index_name):
        op.drop_index(index_name, table_name=table)


def upgrade() -> None:
    # Every step is guarded: the application heals its schema with
    # ``ensure_schema`` (``create_all`` plus additive ``ALTER TABLE``), so this
    # revision is replayed against a database that already has these tables and
    # columns. Unguarded ``add_column``/``create_table`` calls failed there with
    # ``duplicate column name: policy_digest``.
    _add_column("analysis_runs", sa.Column("policy_digest", sa.String(length=64), nullable=True))

    _add_column("verification_checks", sa.Column("baseline_result", sa.Text(), nullable=True))
    _add_column("verification_checks", sa.Column("candidate_result", sa.Text(), nullable=True))

    _add_column("audit_events", sa.Column("prev_hash", sa.String(length=64), nullable=True))
    _add_column("audit_events", sa.Column("entry_hash", sa.String(length=64), nullable=True))
    if not _has_index("audit_events", "ix_audit_events_entry_hash"):
        op.create_index("ix_audit_events_entry_hash", "audit_events", ["entry_hash"])

    if not _has_table("plans"):
        op.create_table(
            "plans",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("analysis_run_id", sa.String(length=36), nullable=False),
            sa.Column("repair_attempt_id", sa.String(length=36), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("tasks", sa.Text(), nullable=True),
            sa.Column("risk_labels", sa.Text(), nullable=True),
            sa.Column("approval_state", sa.String(length=32), nullable=False, server_default="pending"),
            sa.Column("policy_digest", sa.String(length=64), nullable=True),
            sa.Column("replan_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["repair_attempt_id"], ["repair_attempts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_index("plans", "ix_plans_analysis_run_id"):
        op.create_index("ix_plans_analysis_run_id", "plans", ["analysis_run_id"])

    if not _has_table("approvals"):
        op.create_table(
            "approvals",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("plan_id", sa.String(length=36), nullable=False),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("approver", sa.String(length=128), nullable=True),
            sa.Column("decision", sa.String(length=32), nullable=False),
            sa.Column("patch_digest", sa.String(length=64), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_index("approvals", "ix_approvals_plan_id"):
        op.create_index("ix_approvals_plan_id", "approvals", ["plan_id"])

    if not _has_table("commands"):
        op.create_table(
            "commands",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("analysis_run_id", sa.String(length=36), nullable=True),
            sa.Column("repair_attempt_id", sa.String(length=36), nullable=True),
            sa.Column("argv", sa.Text(), nullable=False),
            sa.Column("executable", sa.String(length=255), nullable=True),
            sa.Column("tool_version", sa.String(length=64), nullable=True),
            sa.Column("env_profile", sa.String(length=64), nullable=True),
            sa.Column("cwd", sa.String(length=1024), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("duration_seconds", sa.Float(), nullable=True),
            sa.Column("exit_code", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
            sa.Column("timeout_seconds", sa.Integer(), nullable=True),
            sa.Column("artifact_ref", sa.String(length=512), nullable=True),
            sa.Column("excerpt", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["repair_attempt_id"], ["repair_attempts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
    if not _has_index("commands", "ix_commands_analysis_run_id"):
        op.create_index("ix_commands_analysis_run_id", "commands", ["analysis_run_id"])


def downgrade() -> None:
    _drop_index("ix_commands_analysis_run_id", "commands")
    if _has_table("commands"):
        op.drop_table("commands")
    _drop_index("ix_approvals_plan_id", "approvals")
    if _has_table("approvals"):
        op.drop_table("approvals")
    _drop_index("ix_plans_analysis_run_id", "plans")
    if _has_table("plans"):
        op.drop_table("plans")

    _drop_index("ix_audit_events_entry_hash", "audit_events")
    _drop_column("audit_events", "entry_hash")
    _drop_column("audit_events", "prev_hash")

    _drop_column("verification_checks", "candidate_result")
    _drop_column("verification_checks", "baseline_result")

    _drop_column("analysis_runs", "policy_digest")
