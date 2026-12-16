"""add custom emojis table

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11 00:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the custom_emojis table and status index."""
    op.create_table(
        'custom_emojis',
        sa.Column('custom_emoji_id', sa.Text(), nullable=False),
        sa.Column('blob_path', sa.Text(), nullable=True),
        sa.Column('thumb_path', sa.Text(), nullable=True),
        sa.Column('mime', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('custom_emoji_id'),
    )
    op.create_index('ix_custom_emojis_status', 'custom_emojis', ['status'], unique=False)


def downgrade() -> None:
    """Drop the custom_emojis table and status index."""
    op.drop_index('ix_custom_emojis_status', table_name='custom_emojis')
    op.drop_table('custom_emojis')
