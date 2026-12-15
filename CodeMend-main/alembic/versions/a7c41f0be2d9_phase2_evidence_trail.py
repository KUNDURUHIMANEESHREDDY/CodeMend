"""phase2 evidence trail

Adds the Phase 2 evidence trail to an existing (pre-Phase-2) database:

* ``finding_evidence`` -- one row per scanner observation, pointing at the stored
  raw-output artifact and its SHA-256 checksum (spec section 5.3 provenance);
* ``findings`` -- normalized ``rule_family`` (indexed), ``exploitability``,
  column span, ``symbol``, ``remediation`` and ``sources_count``;
* ``scanner_executions`` -- duration, redacted argv, raw-output checksum,
  parser version, capabilities, network requirement, findings count and reason;
* ``analysis_runs`` -- ``matrix_id`` (which support matrix produced the run);
* ``artifacts`` -- the raw-output store the new table references. The table is
  declared in the ORM but had never been created by an Alembic revision, so a
  deployment that migrated exclusively through Alembic would otherwise have no
  ``artifacts`` table for ``finding_evidence.artifact_id`` to reference.

Every step is guarded, so the revision is safe to run against a database that
was partially self-healed by ``autofix_os.persistence.database.ensure_schema``
(``create_all`` may already have created ``artifacts`` or added columns).

Revision ID: a7c41f0be2d9
Revises: dd909301a090
Create Date: 2026-10-18 05:40:00.000000

"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c41f0be2d9"
down_revision: str | None = "dd909301a090"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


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


def upgrade() -> None:
    # 1. The raw-output artifact store (guarded: create_all may have made it).
    if not _has_table("artifacts"):
        op.create_table(
            "artifacts",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("analysis_run_id", sa.String(length=36), nullable=True),
            sa.Column("repair_attempt_id", sa.String(length=36), nullable=True),
            sa.Column("artifact_type", sa.String(length=64), nullable=False),
            sa.Column("path", sa.String(length=1024), nullable=False),
            sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("redaction_state", sa.String(length=32), nullable=False),
            sa.Column("retention_deadline", sa.DateTime(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["repair_attempt_id"], ["repair_attempts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    # 2. One provenance row per scanner observation.
    if not _has_table("finding_evidence"):
        op.create_table(
            "finding_evidence",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("finding_id", sa.String(length=36), nullable=False),
            sa.Column("analysis_run_id", sa.String(length=36), nullable=True),
            sa.Column("scanner_name", sa.String(length=64), nullable=False),
            sa.Column("scanner_version", sa.String(length=64), nullable=True),
            sa.Column("rule_id", sa.String(length=128), nullable=False),
            sa.Column("tool_status", sa.String(length=32), nullable=True),
            sa.Column("artifact_id", sa.String(length=36), nullable=True),
            sa.Column("artifact_checksum", sa.String(length=64), nullable=True),
            sa.Column("locator", sa.Text(), nullable=True),
            sa.Column("excerpt", sa.Text(), nullable=True),
            sa.Column("payload", sa.Text(), nullable=True),
            sa.Column("is_primary", sa.Boolean(), server_default=sa.text("0"), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["artifact_id"], ["artifacts.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["finding_id"], ["findings.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            op.f("ix_finding_evidence_finding_id"),
            "finding_evidence",
            ["finding_id"],
            unique=False,
        )

    # 3. findings: rule family, richer locations, and provenance count.
    _add_column("findings", sa.Column("rule_family", sa.String(length=160), nullable=True))
    _add_column("findings", sa.Column("exploitability", sa.String(length=16), nullable=True))
    _add_column("findings", sa.Column("start_column", sa.Integer(), nullable=True))
    _add_column("findings", sa.Column("end_column", sa.Integer(), nullable=True))
    _add_column("findings", sa.Column("symbol", sa.String(length=512), nullable=True))
    _add_column("findings", sa.Column("remediation", sa.Text(), nullable=True))
    _add_column(
        "findings",
        sa.Column("sources_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    if _has_table("findings") and not _has_index("findings", op.f("ix_findings_rule_family")):
        op.create_index(op.f("ix_findings_rule_family"), "findings", ["rule_family"], unique=False)

    # 4. scanner_executions: full per-scanner outcome.
    _add_column("scanner_executions", sa.Column("duration_seconds", sa.Float(), nullable=True))
    _add_column("scanner_executions", sa.Column("command_redacted", sa.Text(), nullable=True))
    _add_column("scanner_executions", sa.Column("raw_output_checksum", sa.String(length=64), nullable=True))
    _add_column("scanner_executions", sa.Column("parser_version", sa.String(length=32), nullable=True))
    _add_column("scanner_executions", sa.Column("capabilities", sa.Text(), nullable=True))
    _add_column(
        "scanner_executions",
        sa.Column("requires_network", sa.Boolean(), server_default=sa.text("0"), nullable=False),
    )
    _add_column(
        "scanner_executions",
        sa.Column("findings_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    _add_column("scanner_executions", sa.Column("reason", sa.String(length=512), nullable=True))

    # 5. analysis_runs: which declared support matrix was exercised.
    _add_column("analysis_runs", sa.Column("matrix_id", sa.String(length=64), nullable=True))

    # 6. Columns the ORM declares but that no earlier revision carried. Without
    # them a migrated database cannot even insert the rows the application
    # writes on a normal run (``AnalysisRun.run_type`` is written by every scan).
    # All are nullable, so existing rows are unaffected.
    _add_column("repositories", sa.Column("status", sa.String(length=32), nullable=True))
    _add_column("repositories", sa.Column("organization_id", sa.String(length=36), nullable=True))
    _add_column("analysis_runs", sa.Column("run_type", sa.String(length=32), nullable=True))
    _add_column("repair_tasks", sa.Column("repair_task_id", sa.String(length=36), nullable=True))
    _add_column("repair_attempts", sa.Column("repair_task_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    _drop_column("repair_attempts", "repair_task_id")
    _drop_column("repair_tasks", "repair_task_id")
    _drop_column("analysis_runs", "run_type")
    _drop_column("repositories", "organization_id")
    _drop_column("repositories", "status")
    _drop_column("analysis_runs", "matrix_id")

    for column in (
        "reason",
        "findings_count",
        "requires_network",
        "capabilities",
        "parser_version",
        "raw_output_checksum",
        "command_redacted",
        "duration_seconds",
    ):
        _drop_column("scanner_executions", column)

    if _has_index("findings", op.f("ix_findings_rule_family")):
        op.drop_index(op.f("ix_findings_rule_family"), table_name="findings")
    for column in (
        "sources_count",
        "remediation",
        "symbol",
        "end_column",
        "start_column",
        "exploitability",
        "rule_family",
    ):
        _drop_column("findings", column)

    if _has_table("finding_evidence"):
        if _has_index("finding_evidence", op.f("ix_finding_evidence_finding_id")):
            op.drop_index(op.f("ix_finding_evidence_finding_id"), table_name="finding_evidence")
        op.drop_table("finding_evidence")

    # ``artifacts`` is intentionally not dropped: it predates Phase 2 in the ORM
    # and may hold rows written before this revision ran. Leaving it avoids data
    # loss on a downgrade; Phase 2 simply stops referencing it.
