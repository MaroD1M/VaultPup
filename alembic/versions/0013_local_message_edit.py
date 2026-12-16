"""local message edit fields

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-14 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for name, col in [
        ('local_edited_at', sa.DateTime(timezone=True)),
        ('local_edited_by', sa.String(length=255)),
        ('original_text', sa.Text()),
        ('original_caption', sa.Text()),
        ('original_entities_json', sa.JSON()),
        ('original_caption_entities_json', sa.JSON()),
    ]:
        op.add_column('messages', sa.Column(name, col, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('messages') as batch_op:
        for name in (
            'local_edited_at',
            'local_edited_by',
            'original_text',
            'original_caption',
            'original_entities_json',
            'original_caption_entities_json',
        ):
            batch_op.drop_column(name)
