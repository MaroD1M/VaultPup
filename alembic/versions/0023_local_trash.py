"""soft delete for local threads, messages and replies

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-30 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, Sequence[str], None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # SQLite 原生支持 ADD COLUMN；避免 batch 重建父表在旧容器占用时触发表锁。
    # 同时按列检查保持幂等，兼容旧版迁移中途失败后的重试。
    inspector = sa.inspect(op.get_bind())
    for table in ("local_replies", "local_threads", "local_thread_messages"):
        existing = {column["name"] for column in inspector.get_columns(table)}
        if "is_deleted" not in existing:
            op.add_column(
                table,
                sa.Column(
                    "is_deleted",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            )
        if "deleted_at" not in existing:
            op.add_column(
                table,
                sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in ("local_replies", "local_threads", "local_thread_messages"):
        existing = {column["name"] for column in inspector.get_columns(table)}
        if "deleted_at" in existing:
            op.drop_column(table, "deleted_at")
        if "is_deleted" in existing:
            op.drop_column(table, "is_deleted")
