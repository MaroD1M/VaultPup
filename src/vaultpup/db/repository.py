"""数据访问层。业务层只通过本模块访问数据库（全文检索经 SearchBackend）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import String, and_, case, cast, func, or_, select
from sqlalchemy.orm import selectinload

from vaultpup.db.models import (
    Account,
    Chat,
    ConversationPref,
    LocalAttachment,
    LocalReply,
    Media,
    Message,
    MessageRevision,
    ShareLink,
    utcnow,
)
from vaultpup.db.session import session_scope
from vaultpup.dto import MessageData
from vaultpup.logging import get_logger

log = get_logger(__name__)


def ensure_account(
    kind: str = "bot",
    telegram_id: int = 0,
    *,
    username: str | None = None,
    display_name: str | None = None,
) -> int:
    """确保存在一个账号行（消息外键依赖），返回主键。"""
    with session_scope() as db:
        row = db.scalar(
            select(Account).where(Account.kind == kind, Account.telegram_id == telegram_id)
        )
        if row is None:
            row = Account(
                kind=kind, telegram_id=telegram_id, username=username, display_name=display_name
            )
            db.add(row)
            db.flush()
        return row.id


def _upsert_chat(db, data: MessageData) -> None:
    chat = db.scalar(
        select(Chat).where(
            Chat.account_id == data.account_id,
            Chat.tg_chat_id == data.tg_chat_id,
        )
    )
    if chat is None:
        db.add(
            Chat(
                account_id=data.account_id,
                tg_chat_id=data.tg_chat_id,
                type=data.chat_type or "unknown",
                title=data.chat_title,
                username=data.chat_username,
            )
        )
        return
    if data.chat_type and data.chat_type != chat.type:
        chat.type = data.chat_type
    if data.chat_title and data.chat_title != chat.title:
        chat.title = data.chat_title
    if data.chat_username and data.chat_username != chat.username:
        chat.username = data.chat_username


def find_ready_media_by_unique_id(file_unique_id: str | None, exclude_id: int) -> Media | None:
    if not file_unique_id:
        return None
    with session_scope() as db:
        return db.scalar(
            select(Media)
            .where(
                Media.telegram_file_unique_id == file_unique_id,
                Media.id != exclude_id,
                Media.status == "ready",
                Media.blob_path.is_not(None),
            )
            .order_by(Media.id)
            .limit(1)
        )


def media_for_message(message_id: int) -> list[Media]:
    with session_scope() as db:
        return list(
            db.scalars(select(Media).where(Media.message_id == message_id).order_by(Media.id))
        )


def get_message(message_id: int) -> Message | None:
    with session_scope() as db:
        return db.scalar(
            select(Message).options(selectinload(Message.media)).where(Message.id == message_id)
        )


def archive_stats() -> dict[str, int]:
    """返回 bot 状态命令使用的轻量归档统计。"""
    with session_scope() as db:
        active = Message.is_deleted.is_(False)
        messages = db.scalar(select(func.count()).select_from(Message).where(active)) or 0
        sources = (
            db.scalar(
                select(func.count(func.distinct(Message.tg_chat_id))).where(
                    active, Message.tg_chat_id.is_not(None)
                )
            )
            or 0
        )
        media = db.scalar(select(func.count()).select_from(Media)) or 0
        trash = db.scalar(select(func.count()).select_from(Message).where(Message.is_deleted.is_(True))) or 0
    return {"messages": int(messages), "sources": int(sources), "media": int(media), "trash": int(trash)}


def _pref_fields(pref: dict | None) -> dict:
    return {
        "pinned": bool(pref and pref.get("pinned")),
        "pinned_at": pref.get("pinned_at") if pref else None,
        "sort_order": pref.get("sort_order") if pref else None,
    }


def list_source_chats(limit: int = 100) -> list[dict]:
    """按来源聚合消息，并在数据库侧应用置顶/手动排序与分页。"""
    latest = (
        select(
            Message.tg_chat_id.label("tg_chat_id"),
            Message.text.label("last_text"),
            Message.caption.label("last_caption"),
            Message.content_type.label("last_content_type"),
            Message.sender_name.label("last_sender_name"),
            func.row_number()
            .over(
                partition_by=Message.tg_chat_id,
                order_by=(Message.date.desc(), Message.id.desc()),
            )
            .label("row_number"),
        )
        .where(Message.is_deleted.is_(False))
        .subquery()
    )
    pinned_flag = case((ConversationPref.pinned_at.is_not(None), 0), else_=1)
    null_order_flag = case((ConversationPref.sort_order.is_(None), 0), else_=1)
    pinned_time = case(
        (
            and_(
                ConversationPref.pinned_at.is_not(None),
                ConversationPref.sort_order.is_(None),
            ),
            ConversationPref.pinned_at,
        ),
        else_=None,
    ).desc()
    normal_activity = case(
        (
            and_(
                ConversationPref.pinned_at.is_(None),
                ConversationPref.sort_order.is_(None),
            ),
            func.max(Message.date),
        ),
        else_=None,
    ).desc()
    with session_scope() as db:
        rows = db.execute(
            select(
                Message.tg_chat_id,
                func.count(Message.id),
                func.max(Message.date),
                Chat.type,
                Chat.title,
                Chat.username,
                latest.c.last_text,
                latest.c.last_caption,
                latest.c.last_content_type,
                latest.c.last_sender_name,
                ConversationPref.pinned_at,
                ConversationPref.sort_order,
            )
            .select_from(Message)
            .outerjoin(
                Chat,
                and_(
                    Chat.account_id == Message.account_id,
                    Chat.tg_chat_id == Message.tg_chat_id,
                ),
            )
            .outerjoin(
                latest,
                and_(
                    latest.c.tg_chat_id == Message.tg_chat_id,
                    latest.c.row_number == 1,
                ),
            )
            .outerjoin(
                ConversationPref,
                and_(
                    ConversationPref.kind == "source",
                    ConversationPref.ref_id == cast(Message.tg_chat_id, String),
                ),
            )
            .where(Message.is_deleted.is_(False))
            .group_by(
                Message.tg_chat_id,
                Chat.type,
                Chat.title,
                Chat.username,
                latest.c.last_text,
                latest.c.last_caption,
                latest.c.last_content_type,
                latest.c.last_sender_name,
                ConversationPref.pinned_at,
                ConversationPref.sort_order,
            )
            .order_by(
                pinned_flag.asc(),
                null_order_flag.asc(),
                pinned_time,
                normal_activity,
                ConversationPref.sort_order.asc(),
                func.max(Message.date).desc(),
                Message.tg_chat_id.desc(),
            )
            .limit(max(1, limit))
        ).all()
    out: list[dict] = []
    for (
        chat_id,
        count,
        last_date,
        chat_type,
        title,
        username,
        last_text,
        last_caption,
        last_content_type,
        last_sender_name,
        pinned_at,
        sort_order,
    ) in rows:
        out.append(
            {
                "tg_chat_id": chat_id,
                "message_count": count,
                "last_date": last_date.isoformat() if last_date is not None else None,
                "last_text": last_text,
                "last_caption": last_caption,
                "last_content_type": last_content_type,
                "last_sender_name": last_sender_name,
                "type": chat_type or "unknown",
                "title": title or f"Chat {chat_id}",
                "username": username,
                "pinned": pinned_at is not None,
                "pinned_at": pinned_at.isoformat() if pinned_at is not None else None,
                "sort_order": float(sort_order) if sort_order is not None else None,
            }
        )
    return out

def mark_media_downloading(media_id: int) -> None:
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is not None and media.status != "ready":
            media.status = "downloading"


def mark_media_blob(media_id: int, sha256: str, blob_path: str) -> None:
    """写入内容寻址 blob 后先登记引用，避免慢速转码期间被 GC 误删。"""
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is not None and media.status != "ready":
            media.sha256 = sha256
            media.blob_path = blob_path


def upsert_message(data: MessageData) -> int:
    """按 (account, chat, message_id) 幂等写入消息及其媒体，返回消息主键。

    TODO(M1): 实现完整 upsert（先查后写或 on_conflict），并触发 FTS 索引同步。
    """
    with session_scope() as db:
        _upsert_chat(db, data)
        existing = db.scalar(
            select(Message).where(
                Message.account_id == data.account_id,
                Message.tg_chat_id == data.tg_chat_id,
                Message.tg_message_id == data.tg_message_id,
            )
        )
        if existing is None:
            msg = Message(
                account_id=data.account_id,
                tg_chat_id=data.tg_chat_id,
                tg_message_id=data.tg_message_id,
                source=data.source,
                sender_id=data.sender_id,
                sender_name=data.sender_name,
                forward_kind=data.forward_kind,
                forward_id=data.forward_id,
                forward_name=data.forward_name,
                forward_message_id=data.forward_message_id,
                message_link=data.message_link,
                content_type=data.content_type,
                text=data.text,
                caption=data.caption,
                entities_json=data.entities or None,
                caption_entities_json=data.caption_entities or None,
                media_group_id=data.media_group_id,
                reply_to_message_id=data.reply_to_message_id,
                quote_text=data.quote_text,
                message_thread_id=data.message_thread_id,
                is_topic_message=data.is_topic_message,
                date=data.date or utcnow(),
                edit_date=data.edit_date,
                is_deleted=data.is_deleted,
                raw_json=data.raw,
            )
            db.add(msg)
            db.flush()
            for ref in data.media:
                db.add(
                    Media(
                        message_id=msg.id,
                        kind=ref.kind,
                        telegram_file_id=ref.file_id,
                        telegram_thumb_file_id=ref.thumb_file_id,
                        telegram_file_unique_id=ref.file_unique_id,
                        file_name=ref.file_name,
                        mime=ref.mime,
                        size_bytes=ref.size,
                        width=ref.width,
                        height=ref.height,
                        duration=ref.duration,
                        sticker_format=ref.sticker_format,
                        sticker_emoji=ref.sticker_emoji,
                        has_spoiler=ref.has_spoiler,
                    )
                )
            return msg.id
        return existing.id


def update_message_content(data: MessageData) -> int | None:
    """应用一次编辑：更新可编辑的文本/说明/实体/引用与 edit_date。

    相册可能只存首条消息，若按 message_id 找不到，则回退按 media_group_id 定位。
    """
    with session_scope() as db:
        msg = db.scalar(
            select(Message).where(
                Message.account_id == data.account_id,
                Message.tg_chat_id == data.tg_chat_id,
                Message.tg_message_id == data.tg_message_id,
                Message.is_deleted.is_(False),
            )
        )
        if msg is None and data.media_group_id:
            msg = db.scalar(
                select(Message)
                .where(
                    Message.account_id == data.account_id,
                    Message.tg_chat_id == data.tg_chat_id,
                    Message.media_group_id == data.media_group_id,
                    Message.is_deleted.is_(False),
                )
                .order_by(Message.id)
            )
        if msg is None:
            return None

        changed = False
        if data.text is not None and (
            data.text != msg.text or (data.entities or []) != (msg.entities_json or [])
        ):
            changed = True
        if data.caption is not None and (
            data.caption != msg.caption
            or (data.caption_entities or []) != (msg.caption_entities_json or [])
        ):
            changed = True
        if data.quote_text is not None and data.quote_text != msg.quote_text:
            changed = True
        if changed:
            db.add(
                MessageRevision(
                    message_id=msg.id,
                    text=msg.text,
                    caption=msg.caption,
                    entities_json=msg.entities_json,
                    caption_entities_json=msg.caption_entities_json,
                    quote_text=msg.quote_text,
                    edit_date=msg.edit_date,
                )
            )
        if data.text is not None:
            msg.text = data.text
            msg.entities_json = data.entities or None
        if data.caption is not None:
            msg.caption = data.caption
            msg.caption_entities_json = data.caption_entities or None
        if data.quote_text is not None:
            msg.quote_text = data.quote_text
        msg.edit_date = data.edit_date or utcnow()
        return msg.id


def edit_message_local(
    message_id: int,
    *,
    text: str | None,
    caption: str | None,
    update_text: bool,
    update_caption: bool,
    actor: str | None,
) -> int | None:
    """本地编辑消息文本/说明，保留首次原始内容与 revision。"""
    with session_scope() as db:
        msg = db.get(Message, message_id)
        if msg is None or msg.is_deleted:
            return None
        if msg.local_edited_at is None:
            msg.original_text = msg.text
            msg.original_caption = msg.caption
            msg.original_entities_json = msg.entities_json
            msg.original_caption_entities_json = msg.caption_entities_json
        db.add(
            MessageRevision(
                message_id=msg.id,
                text=msg.text,
                caption=msg.caption,
                entities_json=msg.entities_json,
                caption_entities_json=msg.caption_entities_json,
                quote_text=msg.quote_text,
                edit_date=msg.edit_date,
            )
        )
        if update_text:
            msg.text = text
            msg.entities_json = None
        if update_caption:
            msg.caption = caption
            msg.caption_entities_json = None
        msg.local_edited_at = utcnow()
        msg.local_edited_by = actor
        return msg.id


def revert_message_local(message_id: int, *, actor: str | None) -> int | None:
    """恢复本地编辑前的原始文本/说明，并清空本地编辑标记。"""
    with session_scope() as db:
        msg = db.get(Message, message_id)
        if msg is None or msg.is_deleted or msg.local_edited_at is None:
            return None
        db.add(
            MessageRevision(
                message_id=msg.id,
                text=msg.text,
                caption=msg.caption,
                entities_json=msg.entities_json,
                caption_entities_json=msg.caption_entities_json,
                quote_text=msg.quote_text,
                edit_date=msg.edit_date,
            )
        )
        msg.text = msg.original_text
        msg.caption = msg.original_caption
        msg.entities_json = msg.original_entities_json
        msg.caption_entities_json = msg.original_caption_entities_json
        msg.original_text = None
        msg.original_caption = None
        msg.original_entities_json = None
        msg.original_caption_entities_json = None
        msg.local_edited_at = None
        msg.local_edited_by = actor
        return msg.id


def list_message_revisions(message_id: int, limit: int = 100) -> list[MessageRevision]:
    with session_scope() as db:
        return list(
            db.scalars(
                select(MessageRevision)
                .where(MessageRevision.message_id == message_id)
                .order_by(MessageRevision.id.desc())
                .limit(max(1, min(int(limit), 200)))
            )
        )


def list_messages(
    *,
    account_id: int | None = None,
    chat_id: int | None = None,
    content_type: str | None = None,
    thread_id: int | None = None,
    limit: int = 50,
    cursor: int | None = None,
) -> list[Message]:
    """按 id 倒序分页（cursor=上一页最后一条 id，返回更早的消息）。"""
    with session_scope() as db:
        stmt = (
            select(Message)
            .options(selectinload(Message.media))
            .order_by(Message.id.desc())
            .limit(limit)
        )
        if account_id is not None:
            stmt = stmt.where(Message.account_id == account_id)
        if chat_id is not None:
            stmt = stmt.where(Message.tg_chat_id == chat_id)
        if content_type is not None:
            stmt = stmt.where(Message.content_type == content_type)
        if thread_id is not None:
            stmt = stmt.where(Message.message_thread_id == thread_id)
        stmt = stmt.where(Message.is_deleted.is_(False))
        if cursor is not None:
            stmt = stmt.where(Message.id < cursor)
        return list(db.scalars(stmt))


def lookup_message_id(chat_id: int, tg_message_id: int) -> int | None:
    with session_scope() as db:
        return db.scalar(
            select(Message.id).where(
                Message.tg_chat_id == chat_id,
                Message.tg_message_id == tg_message_id,
                Message.is_deleted.is_(False),
            )
        )


def soft_delete_message(message_id: int) -> dict | None:
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None:
            return None
        if not message.is_deleted:
            message.is_deleted = True
            message.deleted_at = utcnow()
        return {"id": message_id, "soft_deleted": True}


def restore_message(message_id: int) -> bool:
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or not message.is_deleted:
            return False
        message.is_deleted = False
        message.deleted_at = None
        return True


def list_trash(limit: int = 100, offset: int = 0, q: str | None = None) -> list[Message]:
    safe_limit = max(1, min(int(limit), 1000))
    safe_offset = max(0, int(offset))
    keyword = (q or "").strip()
    with session_scope() as db:
        stmt = (
            select(Message)
            .options(selectinload(Message.media))
            .where(Message.is_deleted.is_(True))
        )
        if keyword:
            escaped = (
                keyword.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            stmt = stmt.where(
                or_(
                    Message.text.like(pattern, escape="\\"),
                    Message.caption.like(pattern, escape="\\"),
                    Message.sender_name.like(pattern, escape="\\"),
                )
            )
        return list(
            db.scalars(
                stmt.order_by(Message.deleted_at.desc(), Message.id.desc())
                .limit(safe_limit)
                .offset(safe_offset)
            )
        )


def list_expired_trash_message_ids(
    retention_days: int, *, now: datetime | None = None, limit: int | None = None
) -> list[int]:
    days = int(retention_days)
    if days <= 0:
        return []
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    cutoff = current - timedelta(days=days)
    with session_scope() as db:
        stmt = (
            select(Message.id)
            .where(
                Message.is_deleted.is_(True),
                Message.deleted_at.is_not(None),
                Message.deleted_at < cutoff,
            )
            .order_by(Message.deleted_at, Message.id)
        )
        if limit is not None:
            stmt = stmt.limit(max(1, int(limit)))
        return list(db.scalars(stmt))


def purge_expired_trash(
    retention_days: int,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    limit: int | None = None,
) -> dict[str, int | bool]:
    days = max(0, int(retention_days))
    result: dict[str, int | bool] = {
        "retention_days": days,
        "dry_run": bool(dry_run),
        "candidates": 0,
        "purged": 0,
        "failed": 0,
        "deleted_files": 0,
        "failed_files": 0,
        "share_links": 0,
        "local_candidates": 0,
        "local_purged": 0,
    }
    if days <= 0:
        return result
    from vaultpup.db import local_trash

    message_ids = list_expired_trash_message_ids(days, now=now, limit=limit)
    local_preview = local_trash.purge_expired_local_trash(
        days, now=now, dry_run=True, limit=limit
    )
    result["candidates"] = len(message_ids) + local_preview["candidates"]
    result["local_candidates"] = local_preview["candidates"]
    if dry_run:
        return result
    for message_id in message_ids:
        try:
            outcome = purge_message(message_id)
        except Exception as exc:
            result["failed"] = int(result["failed"]) + 1
            log.warning("trash_purge_message_failed", message_id=message_id, error=str(exc))
            continue
        if outcome is None:
            continue
        result["purged"] = int(result["purged"]) + 1
        result["share_links"] = int(result["share_links"]) + int(outcome["share_links"])
        for raw in outcome["blob_paths"] + outcome["thumb_paths"] + outcome.get("local_paths", []):
            try:
                Path(raw).unlink(missing_ok=True)
            except OSError as exc:
                result["failed_files"] = int(result["failed_files"]) + 1
                log.warning("trash_purge_file_failed", path=str(raw), error=str(exc))
                continue
            result["deleted_files"] = int(result["deleted_files"]) + 1
    local_result = local_trash.purge_expired_local_trash(
        days, now=now, dry_run=False, limit=limit
    )
    result["local_candidates"] = local_result["candidates"]
    result["candidates"] = len(message_ids) + local_result["candidates"]
    result["local_purged"] = local_result["purged"]
    result["purged"] = int(result["purged"]) + local_result["purged"]
    result["failed"] = int(result["failed"]) + local_result["failed"]
    result["deleted_files"] = int(result["deleted_files"]) + local_result["deleted_files"]
    result["failed_files"] = int(result["failed_files"]) + local_result["failed_files"]
    result["share_links"] = int(result["share_links"]) + local_result["share_links"]
    return result


def purge_message(message_id: int) -> dict | None:
    """删除本地消息及其媒体；返回可清理且已无引用的文件路径。"""
    with session_scope() as db:
        message = db.scalar(
            select(Message).options(selectinload(Message.media)).where(Message.id == message_id)
        )
        if message is None:
            return None
        blobs = {m.blob_path for m in message.media if m.blob_path}
        thumbs = {m.thumb_path for m in message.media if m.thumb_path}
        local_rows = list(
            db.scalars(
                select(LocalAttachment)
                .join(LocalReply, LocalAttachment.reply_id == LocalReply.id)
                .where(LocalReply.message_id == message_id)
            )
        )
        local_paths = [
            path
            for row in local_rows
            for path in (row.storage_path, row.thumb_path)
            if path
        ]
        db.delete(message)
        db.flush()
        removable_blobs = []
        for path in blobs:
            still_used = db.scalar(select(Media.id).where(Media.blob_path == path).limit(1))
            if still_used is None:
                removable_blobs.append(path)
        removable_thumbs = []
        for path in thumbs:
            still_used = db.scalar(select(Media.id).where(Media.thumb_path == path).limit(1))
            if still_used is None:
                removable_thumbs.append(path)
        share_rows = list(
            db.scalars(
                select(ShareLink).where(
                    ShareLink.scope_type == "message", ShareLink.scope_id == message_id
                )
            )
        )
        for row in share_rows:
            db.delete(row)
        return {
            "blob_paths": removable_blobs,
            "thumb_paths": sorted(removable_thumbs),
            "local_paths": local_paths,
            "share_links": len(share_rows),
        }


def mark_media_ready(media_id: int, *, sha256: str, blob_path: str, thumb_path: str | None) -> None:
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is None:
            return
        media.sha256 = sha256
        media.blob_path = blob_path
        media.thumb_path = thumb_path
        media.status = "ready"
        media.error = None


def mark_media_failed(media_id: int, error: str) -> None:
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is not None:
            media.status = "failed"
            media.error = error


def delete_media(media_id: int) -> int | None:
    """删除单个媒体占位，返回所属消息 id（用于刷新前端）。"""
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is None:
            return None
        message_id = media.message_id
        db.delete(media)
        return message_id


def reset_media_for_retry(media_id: int) -> bool:
    """把媒体重置为待下载，保留已有路径以便去重/回退。"""
    with session_scope() as db:
        media = db.get(Media, media_id)
        if media is None:
            return False
        media.status = "pending"
        media.error = None
        return True


def list_stuck_media(cutoff: datetime, limit: int = 20) -> list[Media]:
    """返回早于 cutoff 仍停留在 pending/downloading 的媒体。"""
    with session_scope() as db:
        return list(
            db.scalars(
                select(Media)
                .where(
                    Media.status.in_(("pending", "downloading")),
                    Media.created_at <= cutoff,
                )
                .order_by(Media.id)
                .limit(max(1, limit))
            )
        )


def get_media(media_id: int) -> Media | None:
    with session_scope() as db:
        return db.get(Media, media_id)
