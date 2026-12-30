"""indexes for local trash and active thread queries

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-30 01:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: Union[str, Sequence[str], None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES = (
    ("ix_local_replies_trash", "local_replies", ["is_deleted", "deleted_at"]),
    ("ix_local_threads_trash", "local_threads", ["is_deleted", "deleted_at"]),
    (
        "ix_local_thread_messages_thread_active",
        "local_thread_messages",
        ["thread_id", "is_deleted", "created_at"],
    ),
    (
        "ix_local_thread_messages_trash",
        "local_thread_messages",
        ["is_deleted", "deleted_at"],
    ),
)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {
        table: {index["name"] for index in inspector.get_indexes(table)}
        for table in {table for _, table, _ in _INDEXES}
    }
    for name, table, columns in _INDEXES:
        if name not in existing.get(table, set()):
            op.create_index(name, table, columns)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {
        table: {index["name"] for index in inspector.get_indexes(table)}
        for table in {table for _, table, _ in _INDEXES}
    }
    for name, table, _ in reversed(_INDEXES):
        if name in existing.get(table, set()):
            op.drop_index(name, table_name=table)
