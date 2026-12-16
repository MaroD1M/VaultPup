"""把 ORM 行序列化为 API/WebSocket 使用的 JSON 友好字典。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from vaultpup.db.models import Job, Media, Message


def media_dict(x: Media) -> dict[str, Any]:
    return {
        "id": x.id,
        "kind": x.kind,
        "status": x.status,
        "has_spoiler": x.has_spoiler,
        "width": x.width,
        "height": x.height,
        "duration": x.duration,
        "mime": x.mime,
        "file_name": x.file_name,
        "size_bytes": x.size_bytes,
        "sticker_format": x.sticker_format,
        "has_thumb": bool(x.thumb_path),
        "url": f"/media/{x.id}",
        "thumb_url": f"/media/{x.id}?thumb=1",
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def job_dict(j: Job) -> dict[str, Any]:
    return {
        "id": j.id,
        "type": j.type,
        "status": j.status,
        "priority": j.priority,
        "attempts": j.attempts,
        "max_attempts": j.max_attempts,
        "last_error": j.last_error,
        "next_run_at": _iso(j.next_run_at),
        "created_at": _iso(j.created_at),
    }


def message_dict(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "tg_chat_id": m.tg_chat_id,
        "content_type": m.content_type,
        "text": m.text,
        "caption": m.caption,
        "entities": m.entities_json or [],
        "caption_entities": m.caption_entities_json or [],
        "media_group_id": m.media_group_id,
        "reply_to_message_id": m.reply_to_message_id,
        "quote_text": m.quote_text,
        "message_thread_id": m.message_thread_id,
        "is_topic_message": m.is_topic_message,
        "date": _iso(m.date),
        "sender_id": m.sender_id,
        "sender_name": m.sender_name,
        "forward_kind": m.forward_kind,
        "forward_name": m.forward_name,
        "message_link": m.message_link,
        "local_edited_at": _iso(m.local_edited_at),
        "local_edited_by": m.local_edited_by,
        "has_original": m.local_edited_at is not None,
        "media": [media_dict(x) for x in m.media],
    }
