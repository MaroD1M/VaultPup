"""全文搜索 HTTP 路由：GET /api/search?q=&limit=&offset=&type=&chat_id=。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import ColumnElement, exists, select
from sqlalchemy.orm import selectinload

from vaultpup import search_query
from vaultpup.db.models import Media, Message, MessageFolder, MessageTag
from vaultpup.db.search import _utc_naive, search_messages
from vaultpup.db.session import session_scope
from vaultpup.web.auth import require_user
from vaultpup.web.serialize import message_dict

router = APIRouter()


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
    _: str = Depends(require_user),
) -> dict:
    query = (q or "").strip()
    limit = max(1, min(limit, 100))
    offset = max(0, offset)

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

    has_filters = any(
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

    if parsed.text:
        ids = search_messages(
            parsed.text,
            limit=limit + 1,
            offset=offset,
            content_type=type_filter,
            chat_id=chat_filter,
            date_from=date_from_value,
            date_to=date_to_value,
            sender=sender_filter,
            tag_id=tag_filter,
            folder_id=folder_filter,
            has_media=has_media_filter,
        )
    elif has_filters:
        ids = _filter_only_ids(
            limit=limit + 1,
            offset=offset,
            content_type=type_filter,
            chat_id=chat_filter,
            date_from=date_from_value,
            date_to=date_to_value,
            sender=sender_filter,
            tag_id=tag_filter,
            folder_id=folder_filter,
            has_media=has_media_filter,
        )
    else:
        return {
            "items": [],
            "query": query,
            "next_offset": None,
            "warnings": parsed.warnings,
        }

    has_more = len(ids) > limit
    ids = ids[:limit]
    if not ids:
        return {
            "items": [],
            "query": query,
            "next_offset": None,
            "warnings": parsed.warnings,
        }

    with session_scope() as db:
        rows = list(
            db.scalars(
                select(Message)
                .options(selectinload(Message.media))
                .where(Message.id.in_(ids))
            )
        )

    by_id = {row.id: row for row in rows}
    items = [message_dict(by_id[message_id]) for message_id in ids if message_id in by_id]
    next_offset = offset + len(items) if has_more else None
    return {
        "items": items,
        "query": query,
        "next_offset": next_offset,
        "warnings": parsed.warnings,
    }
