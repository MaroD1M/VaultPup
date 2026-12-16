"""local attachment thumbnails

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-14 15:05:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('local_attachments', sa.Column('thumb_path', sa.Text(), nullable=True))
    op.add_column(
        'local_thread_attachments', sa.Column('thumb_path', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table('local_thread_attachments') as batch_op:
        batch_op.drop_column('thumb_path')
    with op.batch_alter_table('local_attachments') as batch_op:
        batch_op.drop_column('thumb_path')
