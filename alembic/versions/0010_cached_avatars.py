"""add cached avatars

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-13 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'avatars',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('tg_id', sa.BigInteger(), nullable=False),
        sa.Column('file_unique_id', sa.String(length=255), nullable=True),
        sa.Column('blob_path', sa.Text(), nullable=True),
        sa.Column('thumb_path', sa.Text(), nullable=True),
        sa.Column('mime', sa.String(length=255), nullable=True),
        sa.Column('size', sa.BigInteger(), nullable=True),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('kind', 'tg_id', name='ux_avatar_kind_tg'),
    )
    op.create_index('ix_avatars_status', 'avatars', ['status'])
    op.create_index('ix_avatars_expires', 'avatars', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_avatars_expires', table_name='avatars')
    op.drop_index('ix_avatars_status', table_name='avatars')
    op.drop_table('avatars')
