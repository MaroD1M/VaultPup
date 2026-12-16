"""hot query indexes

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-16 02:20:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0019"
down_revision: Union[str, Sequence[str], None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_messages_chat_date",
        "messages",
        ["account_id", "tg_chat_id", "date"],
        unique=False,
    )
    op.create_index("ix_messages_date", "messages", ["date"], unique=False)
    op.create_index("ix_media_message", "media", ["message_id"], unique=False)
    op.create_index("ix_media_status", "media", ["status"], unique=False)
    op.create_index(
        "ix_jobs_status_next_run", "jobs", ["status", "next_run_at"], unique=False
    )
    op.create_index(
        "ix_access_rules_lookup",
        "access_rules",
        ["kind", "tg_id", "action", "scope"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_access_rules_lookup", table_name="access_rules")
    op.drop_index("ix_jobs_status_next_run", table_name="jobs")
    op.drop_index("ix_media_status", table_name="media")
    op.drop_index("ix_media_message", table_name="media")
    op.drop_index("ix_messages_date", table_name="messages")
    op.drop_index("ix_messages_chat_date", table_name="messages")
