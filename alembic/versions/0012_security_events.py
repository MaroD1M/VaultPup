"""add security observation events

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-14 04:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'security_events',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('subject_key', sa.String(length=64), nullable=False, unique=True),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('tg_user_id', sa.BigInteger(), nullable=True),
        sa.Column('tg_chat_id', sa.BigInteger(), nullable=True),
        sa.Column('username', sa.String(length=255), nullable=True),
        sa.Column('display_name', sa.String(length=512), nullable=True),
        sa.Column('event_type', sa.String(length=24), nullable=False, server_default='message'),
        sa.Column('event_types', sa.String(length=255), nullable=True),
        sa.Column('command_name', sa.String(length=64), nullable=True),
        sa.Column('content_type', sa.String(length=32), nullable=True),
        sa.Column('media_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('size_bytes', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('text_length', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('content_hash', sa.String(length=64), nullable=True),
        sa.Column('risk_flags', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='observed'),
        sa.Column('count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('first_seen', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_seen', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_security_events_status', 'security_events', ['status', 'last_seen']
    )
    op.create_index(
        'ix_security_events_kind', 'security_events', ['kind', 'tg_user_id']
    )


def downgrade() -> None:
    op.drop_index('ix_security_events_kind', table_name='security_events')
    op.drop_index('ix_security_events_status', table_name='security_events')
    op.drop_table('security_events')
