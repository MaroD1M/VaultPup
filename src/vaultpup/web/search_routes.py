"""全文搜索 HTTP 路由：GET /api/search?q=&limit=&offset=&type=&chat_id=&scope=。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import ColumnElement, exists, select
from sqlalchemy.orm import selectinload

from vaultpup import search_query
from vaultpup.db.models import (
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    Media,
    Message,
    MessageFolder,
    MessageTag,
)
from vaultpup.db.search import _utc_naive, search_local_message_ids, search_messages
from vaultpup.db.session import session_scope
from vaultpup.web.auth import require_user
from vaultpup.web.serialize import message_dict

router = APIRouter()

_SEARCH_SCOPES = {"all", "source", "local"}
_LOCAL_UNSUPPORTED_OPERATORS = {"tag", "folder", "chat"}


def _date(value: str | None, *, end: bool = False) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"日期格式无效: {raw}") from exc
    if len(raw) == 10:
        if end:
            parsed = parsed + timedelta(days=1) - timedelta(microseconds=1)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _operator_date(value: date | None, *, before: bool = False) -> str | None:
    if value is None:
        return None
    if before:
        try:
            value = value - timedelta(days=1)
        except OverflowError:
            return None
    return value.isoformat()


def _fallback(parsed: search_query.ParsedQuery, operator: str, value: str) -> None:
    token = f"{operator}:{value}"
    parsed.text = f"{parsed.text} {token}".strip()
    parsed.warnings.append(f"unknown {operator}: {value}")


def _filter_only_ids(
    *,
    limit: int,
    offset: int,
    content_type: str | None,
    chat_id: int | None,
    date_from: datetime | None,
    date_to: datetime | None,
    sender: str | None,
    tag_id: int | None,
    folder_id: int | None,
    has_media: bool | None,
) -> list[int]:
    filters: list[ColumnElement[bool]] = [Message.is_deleted.is_(False)]
    if content_type is not None:
        filters.append(Message.content_type == content_type)
    if chat_id is not None:
        filters.append(Message.tg_chat_id == chat_id)
    if date_from is not None:
        filters.append(Message.date >= _utc_naive(date_from))
    if date_to is not None:
        filters.append(Message.date <= _utc_naive(date_to))
    if sender:
        escaped = (
            sender.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        filters.append(Message.sender_name.like(f"%{escaped}%", escape="\\"))
    if tag_id is not None:
        filters.append(
            exists().where(MessageTag.message_id == Message.id, MessageTag.tag_id == tag_id)
        )
    if folder_id is not None:
        filters.append(
            exists().where(
                MessageFolder.message_id == Message.id,
                MessageFolder.folder_id == folder_id,
            )
        )
    if has_media is True:
        filters.append(exists().where(Media.message_id == Message.id))
    elif has_media is False:
        filters.append(~exists().where(Media.message_id == Message.id))
    with session_scope() as db:
        stmt = (
            select(Message.id)
            .where(*filters)
            .order_by(Message.date.desc(), Message.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [int(row) for row in db.scalars(stmt)]


def _source_items(ids: list[int]) -> list[dict[str, Any]]:
    if not ids:
        return []
    with session_scope() as db:
        rows = list(
            db.scalars(
                select(Message)
                .options(selectinload(Message.media))
                .where(Message.id.in_(ids))
            )
        )
    by_id = {row.id: row for row in rows}
    return [message_dict(by_id[message_id]) for message_id in ids if message_id in by_id]


def _local_content_type(message: LocalThreadMessage) -> str:
    mimes = [str(item.mime or "") for item in message.attachments]
    if any(mime.startswith("image/") for mime in mimes):
        return "photo"
    if any(mime.startswith("video/") for mime in mimes):
        return "video"
    if any(mime.startswith("audio/") for mime in mimes):
        return "audio"
    if mimes:
        return "document"
    return "text"


def _local_attachment_dict(row: LocalThreadAttachment) -> dict[str, Any]:
    return {
        "id": row.id,
        "file_name": row.file_name,
        "mime": row.mime,
        "size_bytes": row.size_bytes,
        "url": f"/api/local-thread-attachments/{row.id}",
        "thumb_url": f"/api/local-thread-attachments/{row.id}?thumb=1"
        if row.thumb_path
        else None,
    }


def _local_message_item(
    message: LocalThreadMessage,
    thread_title: str,
    primary: Any,
    users_module: Any,
) -> dict[str, Any]:
    origin = getattr(message, "origin", "local") or "local"
    if origin == "collection":
        author_user_id = None
        author_display_name = message.author
        author_avatar_url = None
    else:
        author_user_id = primary.id if primary is not None else None
        author_display_name = (
            (primary.display_name or primary.username)
            if primary is not None
            else message.author
        )
        author_avatar_url = (
            users_module.avatar_url(primary) if primary is not None else None
        )
    attachments = sorted(message.attachments, key=lambda item: item.id)
    created_at = message.created_at.isoformat() if message.created_at else None
    return {
        "kind": "local_message",
        "id": message.id,
        "thread_id": message.thread_id,
        "thread_title": thread_title,
        "origin": origin,
        "author": message.author,
        "author_user_id": author_user_id,
        "author_display_name": author_display_name,
        "author_avatar_url": author_avatar_url,
        "text": message.text,
        "created_at": created_at,
        "updated_at": message.updated_at.isoformat() if message.updated_at else None,
        "date": created_at,
        "sender_name": author_display_name,
        "content_type": _local_content_type(message),
        "attachment_count": len(attachments),
        "attachments": [_local_attachment_dict(item) for item in attachments],
    }


def _local_items(ids: list[int]) -> list[dict[str, Any]]:
    if not ids:
        return []
    from vaultpup.db import users

    with session_scope() as db:
        rows = db.execute(
            select(LocalThreadMessage, LocalThread.title)
            .join(LocalThread, LocalThread.id == LocalThreadMessage.thread_id)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id.in_(ids))
        ).all()
        primary = users.get_primary()
        by_id = {
            message.id: _local_message_item(message, title, primary, users)
            for message, title in rows
        }
    return [by_id[message_id] for message_id in ids if message_id in by_id]


def _item_datetime(item: dict[str, Any]) -> datetime:
    raw = item.get("date") or item.get("created_at")
    if not raw:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _sender_matches_primary(sender: str | None) -> bool:
    if not sender:
        return False
    from vaultpup.db import users

    primary = users.get_primary()
    if primary is None:
        return False
    needle = sender.strip().lower()
    if not needle:
        return False
    return any(
        needle in (value or "").lower()
        for value in (primary.display_name, primary.username)
    )


def _merge_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        items,
        key=lambda item: (
            _item_datetime(item),
            1 if item.get("kind") == "local_message" else 0,
            int(item.get("id") or 0),
        ),
        reverse=True,
    )


@router.get("/api/search")
def search(
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    content_type: str | None = Query(default=None, alias="type"),
    chat_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sender: str | None = None,
    tag_id: int | None = None,
    folder_id: int | None = None,
    has_media: bool | None = None,
    scope: str = "all",
    _: str = Depends(require_user),
) -> dict:
    query = (q or "").strip()
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    scope = (scope or "all").strip().lower()
    if scope not in _SEARCH_SCOPES:
        raise HTTPException(status_code=400, detail="scope 必须是 all、source 或 local")

    if not query:
        return {"items": [], "query": "", "next_offset": None, "warnings": []}

    parsed = search_query.parse_query(query)

    explicit_type = content_type.strip() if isinstance(content_type, str) else ""
    type_filter = explicit_type or parsed.content_type

    explicit_sender = (sender or "").strip() or None
    sender_filter = explicit_sender if explicit_sender is not None else parsed.sender

    has_media_filter = has_media if has_media is not None else parsed.has_media

    explicit_from = (date_from or "").strip()
    explicit_to = (date_to or "").strip()
    date_from_raw = explicit_from or _operator_date(parsed.after)
    date_to_raw = explicit_to or _operator_date(parsed.before, before=True)

    if scope == "local":
        tag_filter = None
        folder_filter = None
        chat_filter = None
        for operator in sorted(_LOCAL_UNSUPPORTED_OPERATORS):
            value = getattr(parsed, operator)
            if value is not None:
                parsed.warnings.append(f"{operator} filter only applies to source messages")
    else:
        tag_filter = tag_id
        if tag_filter is None and parsed.tag is not None:
            tag_filter = search_query.resolve_tag_id(parsed.tag)
            if tag_filter is None:
                _fallback(parsed, "tag", parsed.tag)

        folder_filter = folder_id
        if folder_filter is None and parsed.folder is not None:
            folder_filter = search_query.resolve_folder_id(parsed.folder)
            if folder_filter is None:
                _fallback(parsed, "folder", parsed.folder)

        chat_filter = chat_id
        if chat_filter is None and parsed.chat is not None:
            chat_filter = search_query.resolve_chat_id(parsed.chat)
            if chat_filter is None:
                _fallback(parsed, "chat", parsed.chat)

    date_from_value = _date(date_from_raw)
    date_to_value = _date(date_to_raw, end=True)

    source_has_filters = any(
        (
            type_filter is not None,
            chat_filter is not None,
            date_from_value is not None,
            date_to_value is not None,
            sender_filter is not None,
            tag_filter is not None,
            folder_filter is not None,
            has_media_filter is not None,
        )
    )
    local_has_filters = any(
        (
            type_filter is not None,
            date_from_value is not None,
            date_to_value is not None,
            sender_filter is not None,
            has_media_filter is not None,
        )
    )

    def source_ids(max_items: int, skip: int) -> list[int]:
        if parsed.text:
            return search_messages(
                parsed.text,
                limit=max_items,
                offset=skip,
                content_type=type_filter,
                chat_id=chat_filter,
                date_from=date_from_value,
                date_to=date_to_value,
                sender=sender_filter,
                tag_id=tag_filter,
                folder_id=folder_filter,
                has_media=has_media_filter,
            )
        if source_has_filters:
            return _filter_only_ids(
                limit=max_items,
                offset=skip,
                content_type=type_filter,
                chat_id=chat_filter,
                date_from=date_from_value,
                date_to=date_to_value,
                sender=sender_filter,
                tag_id=tag_filter,
                folder_id=folder_filter,
                has_media=has_media_filter,
            )
        return []

    local_sender_primary = _sender_matches_primary(sender_filter)

    def local_ids(max_items: int, skip: int) -> list[int]:
        if not parsed.text and not local_has_filters:
            return []
        return search_local_message_ids(
            parsed.text,
            limit=max_items,
            offset=skip,
            content_type=type_filter,
            date_from=date_from_value,
            date_to=date_to_value,
            sender=sender_filter,
            has_media=has_media_filter,
            include_local_origin=local_sender_primary,
        )

    if scope == "source":
        ids = source_ids(limit + 1, offset)
        has_more = len(ids) > limit
        ids = ids[:limit]
        if not ids:
            return {
                "items": [],
                "query": query,
                "next_offset": None,
                "warnings": parsed.warnings,
            }
        items = _source_items(ids)
        next_offset = offset + len(items) if has_more else None
        return {
            "items": items,
            "query": query,
            "next_offset": next_offset,
            "warnings": parsed.warnings,
        }

    if scope == "local":
        ids = local_ids(limit + 1, offset)
        has_more = len(ids) > limit
        ids = ids[:limit]
        if not ids:
            return {
                "items": [],
                "query": query,
                "next_offset": None,
                "warnings": parsed.warnings,
            }
        items = _local_items(ids)
        next_offset = offset + len(items) if has_more else None
        return {
            "items": items,
            "query": query,
            "next_offset": next_offset,
            "warnings": parsed.warnings,
        }

    candidate_limit = min(offset + limit + 1, 5000)
    source_page = _source_items(source_ids(candidate_limit, 0))
    source_only_filter = any(
        value is not None for value in (chat_filter, tag_filter, folder_filter)
    )
    local_page = [] if source_only_filter else _local_items(local_ids(candidate_limit, 0))
    merged = _merge_items([*source_page, *local_page])
    page = merged[offset : offset + limit]
    has_more = len(merged) > offset + limit
    next_offset = offset + len(page) if has_more else None
    return {
        "items": page,
        "query": query,
        "next_offset": next_offset,
        "warnings": parsed.warnings,
    }
