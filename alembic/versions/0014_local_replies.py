"""local replies and attachments

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-14 13:40:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'local_replies',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=False),
        sa.Column('author', sa.String(length=255), nullable=True),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_local_replies_message', 'local_replies', ['message_id', 'created_at']
    )
    op.create_table(
        'local_attachments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('reply_id', sa.Integer(), nullable=False),
        sa.Column('file_name', sa.String(length=512), nullable=True),
        sa.Column('mime', sa.String(length=255), nullable=True),
        sa.Column('size_bytes', sa.BigInteger(), nullable=True),
        sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['reply_id'], ['local_replies.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_local_attachments_reply', 'local_attachments', ['reply_id']
    )


def downgrade() -> None:
    op.drop_index('ix_local_attachments_reply', table_name='local_attachments')
    op.drop_table('local_attachments')
    op.drop_index('ix_local_replies_message', table_name='local_replies')
    op.drop_table('local_replies')
