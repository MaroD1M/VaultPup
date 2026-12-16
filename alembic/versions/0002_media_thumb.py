"""add telegram thumbnail file id to media

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable Telegram thumbnail file_id column."""
    op.add_column(
        'media', sa.Column('telegram_thumb_file_id', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    """Drop Telegram thumbnail file_id column."""
    with op.batch_alter_table('media', schema=None) as batch_op:
        batch_op.drop_column('telegram_thumb_file_id')
