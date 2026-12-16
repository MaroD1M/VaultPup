"""自定义表情（Custom Emoji）任务与状态存取。"""

from __future__ import annotations

from sqlalchemy import select

from vaultpup.db.models import CustomEmoji
from vaultpup.db.session import session_scope


def ensure_job(custom_emoji_id: str) -> CustomEmoji:
    """确保存在一行任务记录（默认 pending），返回该行。"""
    with session_scope() as db:
        row = db.get(CustomEmoji, custom_emoji_id)
        if row is None:
            row = CustomEmoji(custom_emoji_id=custom_emoji_id, status="pending")
            db.add(row)
            db.flush()
        return row


def get(custom_emoji_id: str) -> CustomEmoji | None:
    with session_scope() as db:
        return db.get(CustomEmoji, custom_emoji_id)


def mark_downloading(custom_emoji_id: str) -> None:
    with session_scope() as db:
        row = db.get(CustomEmoji, custom_emoji_id)
        if row is None:
            row = CustomEmoji(custom_emoji_id=custom_emoji_id)
            db.add(row)
        if row.status != "ready":
            row.status = "downloading"
            row.error = None


def mark_blob(custom_emoji_id: str, blob_path: str) -> None:
    with session_scope() as db:
        row = db.get(CustomEmoji, custom_emoji_id)
        if row is None:
            row = CustomEmoji(custom_emoji_id=custom_emoji_id)
            db.add(row)
        if row.status != "ready":
            row.blob_path = blob_path


def mark_ready(
    custom_emoji_id: str,
    blob_path: str,
    thumb_path: str | None,
    mime: str | None,
) -> None:
    with session_scope() as db:
        row = db.get(CustomEmoji, custom_emoji_id)
        if row is None:
            row = CustomEmoji(custom_emoji_id=custom_emoji_id)
            db.add(row)
        row.blob_path = blob_path
        row.thumb_path = thumb_path
        row.mime = mime
        row.status = "ready"
        row.error = None


def mark_failed(custom_emoji_id: str, error: str) -> None:
    with session_scope() as db:
        row = db.get(CustomEmoji, custom_emoji_id)
        if row is None:
            row = CustomEmoji(custom_emoji_id=custom_emoji_id)
            db.add(row)
        if row.status == "ready":
            return
        row.status = "failed"
        row.error = error[:2000]


def pending_ids() -> list[str]:
    with session_scope() as db:
        stmt = (
            select(CustomEmoji.custom_emoji_id)
            .where(CustomEmoji.status == "pending")
            .order_by(CustomEmoji.created_at, CustomEmoji.custom_emoji_id)
        )
        return list(db.scalars(stmt))
