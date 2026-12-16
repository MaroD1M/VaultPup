"""add share password and access stats

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('share_links') as batch:
        batch.add_column(sa.Column('password_hash', sa.Text(), nullable=True))
        batch.add_column(
            sa.Column('view_count', sa.Integer(), nullable=False, server_default='0')
        )
        batch.add_column(
            sa.Column('last_viewed_at', sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table('share_links') as batch:
        batch.drop_column('last_viewed_at')
        batch.drop_column('view_count')
        batch.drop_column('password_hash')
