"""add_commit_sha_to_findings

Revision ID: dd909301a090
Revises: 15cfe4cd6b35
Create Date: 2026-10-17 21:18:33.615501

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dd909301a090'
down_revision: Union[str, None] = '15cfe4cd6b35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("commit_sha", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "commit_sha")