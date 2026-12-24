"""local message origin for collection submissions

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-24 01:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, Sequence[str], None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "local_thread_messages",
        sa.Column("origin", sa.String(length=16), nullable=False, server_default="local"),
    )
    op.add_column(
        "local_thread_messages",
        sa.Column("collection_token", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("local_thread_messages", "collection_token")
    op.drop_column("local_thread_messages", "origin")
