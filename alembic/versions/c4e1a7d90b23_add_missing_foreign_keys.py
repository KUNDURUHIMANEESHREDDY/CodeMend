"""the three foreign keys the ORM declares but the chain never created

The earlier evidence-trail revision added ``repair_tasks.repair_task_id``,
``repair_attempts.repair_task_id`` and ``repositories.organization_id`` as plain
columns so that a migrated database could insert the rows the application writes.
The ORM declares them as real foreign keys, so a deployment that migrated only
through Alembic ended up with a weaker schema than ``create_all`` builds: broken
references were accepted and ``compare_metadata`` reported three differences.

SQLite cannot ``ALTER TABLE ADD CONSTRAINT``, so each key is added through
``batch_alter_table``, which rebuilds the table from reflection and copies its
rows. Every step is guarded by an inspection of the existing keys, so replaying
this revision against a database that already has them (the normal state, since
the application heals its schema with ``ensure_schema``) is a no-op.

The ``ON DELETE`` clause is part of the key's identity for Alembic's metadata
comparison, so each key carries the action the ORM declares: ``CASCADE`` for the
two ``repair_task_id`` columns and ``SET NULL`` for ``repositories``.
``organization_id``. A database that already carries the key with a different
action is corrected rather than left mismatched.

Revision ID: c4e1a7d90b23
Revises: 7f3a91c2b4d8
Create Date: 2026-10-20 05:40:00.000000

"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e1a7d90b23"
down_revision: str | None = "7f3a91c2b4d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: ``(table, constrained column, referred table, constraint name, on delete)``.
_KEYS: tuple[tuple[str, str, str, str, str], ...] = (
    ("repair_attempts", "repair_task_id", "repair_tasks", "fk_repair_attempts_repair_task_id", "CASCADE"),
    ("repair_tasks", "repair_task_id", "repair_tasks", "fk_repair_tasks_repair_task_id", "CASCADE"),
    ("repositories", "organization_id", "organizations", "fk_repositories_organization_id", "SET NULL"),
)


def _inspector() -> Any:
    return sa.inspect(op.get_bind())


def _has_table(name: str) -> bool:
    return bool(_inspector().has_table(name))


def _existing_key(table: str, column: str, referred_table: str) -> dict[str, Any] | None:
    """The foreign key from *column* to *referred_table*, if the table has one."""
    if not _has_table(table):
        return None
    for key in _inspector().get_foreign_keys(table):
        if list(key.get("constrained_columns") or []) == [column] and key.get("referred_table") == referred_table:
            return key
    return None


def upgrade() -> None:
    for table, column, referred, name, ondelete in _KEYS:
        existing = _existing_key(table, column, referred)
        if existing is not None and (existing.get("options") or {}).get("ondelete") == ondelete:
            continue
        with op.batch_alter_table(table) as batch:
            if existing is not None:
                # The key exists with the wrong action: replace it so the
                # migrated schema matches what ``create_all`` builds.
                batch.drop_constraint(existing.get("name") or name, type_="foreignkey")
            batch.create_foreign_key(name, referred, [column], ["id"], ondelete=ondelete)


def downgrade() -> None:
    for table, column, referred, _name, _ondelete in _KEYS:
        existing = _existing_key(table, column, referred)
        if existing is None:
            continue
        constraint = existing.get("name")
        if not constraint:
            # SQLite cannot drop an unnamed constraint by name.
            continue
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(constraint, type_="foreignkey")
