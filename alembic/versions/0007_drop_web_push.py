"""drop web push subscriptions

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS push_subscriptions")
    op.execute(
        "DELETE FROM settings WHERE key IN ('web_push_on_ingest', 'web_push_vapid_sub')"
    )
    op.execute("DELETE FROM secrets WHERE key = 'vapid_private_pem'")


def downgrade() -> None:
    # Web Push 已移除；回滚不恢复订阅表，避免引入无效功能。
    pass
