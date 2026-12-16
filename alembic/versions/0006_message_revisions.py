"""add message revisions

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11 10:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0006'
down_revision: Union[str, Sequence[str], None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'message_revisions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('caption', sa.Text(), nullable=True),
        sa.Column('entities_json', sa.JSON(), nullable=True),
        sa.Column('caption_entities_json', sa.JSON(), nullable=True),
        sa.Column('quote_text', sa.Text(), nullable=True),
        sa.Column('edit_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_message_revisions_message', 'message_revisions', ['message_id']
    )


def downgrade() -> None:
    op.drop_index('ix_message_revisions_message', table_name='message_revisions')
    op.drop_table('message_revisions')
