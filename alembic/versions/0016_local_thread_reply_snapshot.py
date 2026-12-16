"""local thread reply snapshot

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-14 14:35:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'local_thread_messages',
        sa.Column('reply_snapshot', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table('local_thread_messages') as batch_op:
        batch_op.drop_column('reply_snapshot')
