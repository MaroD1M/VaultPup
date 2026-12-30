"""本地内容（本地会话、消息、回复）的回收站：软删除、恢复与永久清理。"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import selectinload

from vaultpup.db.models import (
    CollectionLink,
    LocalAttachment,
    LocalReply,
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    Message,
    ShareLink,
    utcnow,
)
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _recompute_collection_quota(db: Any, token: str | None) -> None:
    if not token:
        return
    link = db.get(CollectionLink, token)
    if link is None:
        return
    rows = list(
        db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .join(LocalThread, LocalThread.id == LocalThreadMessage.thread_id)
            .where(
                LocalThreadMessage.collection_token == token,
                LocalThreadMessage.is_deleted.is_(False),
                LocalThread.is_deleted.is_(False),
            )
        )
    )
    link.submission_count = len(rows)
    link.submitted_bytes = sum(
        int(item.size_bytes or 0)
        for message in rows
        for item in message.attachments
    )


def _thread_messages(db: Any, thread_id: int) -> list[LocalThreadMessage]:
    return list(
        db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.thread_id == thread_id)
        )
    )


def _message_paths(message: LocalThreadMessage) -> list[str]:
    return [
        path
        for item in message.attachments
        for path in (item.storage_path, item.thumb_path)
        if path
    ]


def _reply_paths(reply: LocalReply) -> list[str]:
    return [
        path
        for item in reply.attachments
        for path in (item.storage_path, item.thumb_path)
        if path
    ]


def soft_delete_local_message(message_id: int) -> dict | None:
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None:
            return None
        thread = db.get(LocalThread, message.thread_id)
        if thread is None or thread.is_deleted:
            return None
        if not message.is_deleted:
            message.is_deleted = True
            message.deleted_at = utcnow()
        if getattr(message, "origin", "local") == "collection":
            _recompute_collection_quota(db, message.collection_token)
        return {"id": message_id, "soft_deleted": True}


def restore_local_message(message_id: int) -> bool:
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None or not message.is_deleted:
            return False
        thread = db.get(LocalThread, message.thread_id)
        if thread is None or thread.is_deleted:
            return False
        message.is_deleted = False
        message.deleted_at = None
        if getattr(message, "origin", "local") == "collection":
            _recompute_collection_quota(db, message.collection_token)
        return True


def purge_local_message(message_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None or not message.is_deleted:
            return None
        paths = _message_paths(message)
        share_rows = list(
            db.scalars(
                select(ShareLink).where(
                    ShareLink.scope_type == "local_message",
                    ShareLink.scope_id == message_id,
                )
            )
        )
        for row in share_rows:
            db.delete(row)
        db.delete(message)
        return {"paths": paths, "share_links": len(share_rows)}


def soft_delete_local_reply(reply_id: int) -> dict | None:
    with session_scope() as db:
        reply = db.get(LocalReply, reply_id)
        if reply is None:
            return None
        message = db.get(Message, reply.message_id)
        if message is None or message.is_deleted:
            return None
        if not reply.is_deleted:
            reply.is_deleted = True
            reply.deleted_at = utcnow()
        return {"id": reply_id, "soft_deleted": True}


def restore_local_reply(reply_id: int) -> bool:
    with session_scope() as db:
        reply = db.get(LocalReply, reply_id)
        if reply is None or not reply.is_deleted:
            return False
        message = db.get(Message, reply.message_id)
        if message is None or message.is_deleted:
            return False
        reply.is_deleted = False
        reply.deleted_at = None
        return True


def purge_local_reply(reply_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        reply = db.scalars(
            select(LocalReply)
            .options(selectinload(LocalReply.attachments))
            .where(LocalReply.id == reply_id)
        ).first()
        if reply is None or not reply.is_deleted:
            return None
        paths = _reply_paths(reply)
        db.delete(reply)
        return {"paths": paths, "share_links": 0}


def soft_delete_local_thread(thread_id: int) -> dict | None:
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None:
            return None
        if not thread.is_deleted:
            thread.is_deleted = True
            thread.deleted_at = utcnow()
        tokens = {
            message.collection_token
            for message in _thread_messages(db, thread_id)
            if message.collection_token
        }
        for token in tokens:
            _recompute_collection_quota(db, token)
        return {"id": thread_id, "soft_deleted": True}


def restore_local_thread(thread_id: int) -> bool:
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None or not thread.is_deleted:
            return False
        thread.is_deleted = False
        thread.deleted_at = None
        tokens = {
            message.collection_token
            for message in _thread_messages(db, thread_id)
            if message.collection_token
        }
        for token in tokens:
            _recompute_collection_quota(db, token)
        return True


def purge_local_thread(thread_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None or not thread.is_deleted:
            return None
        messages = _thread_messages(db, thread_id)
        paths = [path for message in messages for path in _message_paths(message)]
        message_ids = [message.id for message in messages]
        share_rows = []
        if message_ids:
            share_rows = list(
                db.scalars(
                    select(ShareLink).where(
                        ShareLink.scope_type == "local_message",
                        ShareLink.scope_id.in_(message_ids),
                    )
                )
            )
            for row in share_rows:
                db.delete(row)
        db.execute(delete(CollectionLink).where(CollectionLink.thread_id == thread_id))
        db.delete(thread)
        return {"paths": paths, "share_links": len(share_rows)}


def _like_pattern(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    return f"%{escaped}%"


def query_local_trash(
    limit: int = 200,
    offset: int = 0,
    kind: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit), 1000))
    safe_offset = max(0, int(offset))
    safe_kind = kind if kind in ("local_message", "local_reply", "local_thread") else None
    keyword = (q or "").strip()
    candidate_limit = min(safe_offset + safe_limit + 1, 2000)
    pattern = _like_pattern(keyword) if keyword else None
    with session_scope() as db:
        threads: list[LocalThread] = []
        if safe_kind in (None, "local_thread"):
            thread_stmt = select(LocalThread).where(LocalThread.is_deleted.is_(True))
            if pattern:
                thread_stmt = thread_stmt.where(
                    LocalThread.title.like(pattern, escape="\\")
                )
            threads = list(
                db.scalars(
                    thread_stmt.order_by(
                        LocalThread.deleted_at.desc(), LocalThread.id.desc()
                    ).limit(candidate_limit)
                )
            )
        thread_counts = dict(
            db.execute(
                select(LocalThreadMessage.thread_id, func.count())
                .where(
                    LocalThreadMessage.thread_id.in_([row.id for row in threads]),
                    LocalThreadMessage.is_deleted.is_(False),
                )
                .group_by(LocalThreadMessage.thread_id)
            ).all()
        ) if threads else {}

        message_rows: list[Any] = []
        if safe_kind in (None, "local_message"):
            message_stmt = (
                select(LocalThreadMessage, LocalThread.title)
                .join(LocalThread, LocalThread.id == LocalThreadMessage.thread_id)
                .where(
                    LocalThreadMessage.is_deleted.is_(True),
                    LocalThread.is_deleted.is_(False),
                )
            )
            if pattern:
                message_stmt = message_stmt.where(
                    or_(
                        LocalThreadMessage.text.like(pattern, escape="\\"),
                        LocalThreadMessage.author.like(pattern, escape="\\"),
                        exists().where(
                            LocalThreadAttachment.message_id == LocalThreadMessage.id,
                            LocalThreadAttachment.file_name.like(pattern, escape="\\"),
                        ),
                    )
                )
            message_rows = list(
                db.execute(
                    message_stmt.order_by(
                        LocalThreadMessage.deleted_at.desc(), LocalThreadMessage.id.desc()
                    ).limit(candidate_limit)
                ).all()
            )
        message_ids = [row[0].id for row in message_rows]
        attachment_counts = (
            dict(
                db.execute(
                    select(LocalThreadAttachment.message_id, func.count())
                    .where(LocalThreadAttachment.message_id.in_(message_ids))
                    .group_by(LocalThreadAttachment.message_id)
                ).all()
            )
            if message_ids
            else {}
        )

        reply_rows: list[Any] = []
        if safe_kind in (None, "local_reply"):
            reply_stmt = (
                select(LocalReply, Message.text)
                .join(Message, Message.id == LocalReply.message_id)
                .where(
                    LocalReply.is_deleted.is_(True),
                    Message.is_deleted.is_(False),
                )
            )
            if pattern:
                reply_stmt = reply_stmt.where(
                    or_(
                        LocalReply.text.like(pattern, escape="\\"),
                        LocalReply.author.like(pattern, escape="\\"),
                    )
                )
            reply_rows = list(
                db.execute(
                    reply_stmt.order_by(
                        LocalReply.deleted_at.desc(), LocalReply.id.desc()
                    ).limit(candidate_limit)
                ).all()
            )
        reply_ids = [row[0].id for row in reply_rows]
        reply_attachment_counts = (
            dict(
                db.execute(
                    select(LocalAttachment.reply_id, func.count())
                    .where(LocalAttachment.reply_id.in_(reply_ids))
                    .group_by(LocalAttachment.reply_id)
                ).all()
            )
            if reply_ids
            else {}
        )

        items: list[dict[str, Any]] = []
        for thread in threads:
            items.append(
                {
                    "kind": "local_thread",
                    "id": thread.id,
                    "title": thread.title,
                    "message_count": int(thread_counts.get(thread.id, 0)),
                    "created_at": thread.created_at.isoformat() if thread.created_at else None,
                    "updated_at": thread.updated_at.isoformat() if thread.updated_at else None,
                    "deleted_at": thread.deleted_at.isoformat() if thread.deleted_at else None,
                }
            )
        for message, thread_title in message_rows:
            items.append(
                {
                    "kind": "local_message",
                    "id": message.id,
                    "thread_id": message.thread_id,
                    "thread_title": thread_title,
                    "author": message.author,
                    "origin": getattr(message, "origin", "local") or "local",
                    "text": message.text,
                    "attachment_count": int(attachment_counts.get(message.id, 0)),
                    "created_at": message.created_at.isoformat() if message.created_at else None,
                    "updated_at": message.updated_at.isoformat() if message.updated_at else None,
                    "deleted_at": message.deleted_at.isoformat() if message.deleted_at else None,
                }
            )
        for reply, parent_text in reply_rows:
            items.append(
                {
                    "kind": "local_reply",
                    "id": reply.id,
                    "message_id": reply.message_id,
                    "message_text": parent_text,
                    "author": reply.author,
                    "text": reply.text,
                    "attachment_count": int(reply_attachment_counts.get(reply.id, 0)),
                    "created_at": reply.created_at.isoformat() if reply.created_at else None,
                    "updated_at": reply.updated_at.isoformat() if reply.updated_at else None,
                    "deleted_at": reply.deleted_at.isoformat() if reply.deleted_at else None,
                }
            )
        items.sort(
            key=lambda item: (_as_utc_text(item.get("deleted_at")), item["id"]),
            reverse=True,
        )
        page = items[safe_offset : safe_offset + safe_limit]
        has_more = len(items) > safe_offset + safe_limit
        return {
            "items": page,
            "next_offset": safe_offset + len(page) if has_more else None,
        }


def list_local_trash(limit: int = 200) -> list[dict[str, Any]]:
    return query_local_trash(limit=limit)["items"]


def _as_utc_text(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return _as_utc(parsed) or datetime.min.replace(tzinfo=timezone.utc)


def purge_expired_local_trash(
    retention_days: int,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    limit: int | None = None,
) -> dict[str, int]:
    days = int(retention_days)
    result = {"candidates": 0, "purged": 0, "failed": 0, "deleted_files": 0, "failed_files": 0, "share_links": 0}
    if days <= 0:
        return result
    current = _as_utc(now) or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=days)
    with session_scope() as db:
        thread_ids = list(
            db.scalars(
                select(LocalThread.id)
                .where(
                    LocalThread.is_deleted.is_(True),
                    LocalThread.deleted_at.is_not(None),
                    LocalThread.deleted_at < cutoff,
                )
                .order_by(LocalThread.deleted_at, LocalThread.id)
            )
        )
        message_ids = list(
            db.scalars(
                select(LocalThreadMessage.id)
                .join(LocalThread, LocalThread.id == LocalThreadMessage.thread_id)
                .where(
                    LocalThreadMessage.is_deleted.is_(True),
                    LocalThreadMessage.deleted_at.is_not(None),
                    LocalThreadMessage.deleted_at < cutoff,
                    LocalThread.is_deleted.is_(False),
                )
                .order_by(LocalThreadMessage.deleted_at, LocalThreadMessage.id)
            )
        )
        reply_ids = list(
            db.scalars(
                select(LocalReply.id)
                .join(Message, Message.id == LocalReply.message_id)
                .where(
                    LocalReply.is_deleted.is_(True),
                    LocalReply.deleted_at.is_not(None),
                    LocalReply.deleted_at < cutoff,
                    or_(
                        Message.is_deleted.is_(False),
                        Message.deleted_at.is_(None),
                        Message.deleted_at >= cutoff,
                    ),
                )
                .order_by(LocalReply.deleted_at, LocalReply.id)
            )
        )
    tasks = [("thread", value) for value in thread_ids]
    tasks += [("message", value) for value in message_ids]
    tasks += [("reply", value) for value in reply_ids]
    if limit is not None:
        tasks = tasks[: max(1, int(limit))]
    result["candidates"] = len(tasks)
    if dry_run:
        return result

    for kind, item_id in tasks:
        try:
            if kind == "thread":
                outcome = purge_local_thread(item_id)
            elif kind == "message":
                outcome = purge_local_message(item_id)
            else:
                outcome = purge_local_reply(item_id)
        except Exception as exc:  # noqa: BLE001 - 单项失败不阻断其余清理
            result["failed"] += 1
            log.warning("local_trash_purge_failed", kind=kind, item_id=item_id, error=str(exc))
            continue
        if outcome is None:
            continue
        result["purged"] += 1
        result["share_links"] += int(outcome.get("share_links") or 0)
        if kind == "thread":
            from vaultpup.config import get_settings

            shutil.rmtree(
                get_settings().data_dir / "local" / "threads" / str(item_id),
                ignore_errors=True,
            )
        for raw in outcome.get("paths") or []:
            from pathlib import Path

            try:
                Path(raw).unlink(missing_ok=True)
                result["deleted_files"] += 1
            except OSError as exc:
                result["failed_files"] += 1
                log.warning("local_trash_purge_file_failed", path=str(raw), error=str(exc))
    return result
