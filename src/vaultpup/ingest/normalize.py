"""把 Bot 消息归一化为 MessageData（纯函数，无 IO，便于单测）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from vaultpup.dto import ContentType, ForwardKind, MediaRef, MessageData


def _forward(msg: Any) -> tuple[ForwardKind, int | None, str | None, int | None]:
    """解析 aiogram 的 forward_origin（用户 / 隐藏用户 / 群 / 频道）。"""
    origin = getattr(msg, "forward_origin", None)
    if origin is None:
        return "none", None, None, None
    name = getattr(origin, "type", None)
    if name == "user":
        u = getattr(origin, "sender_user", None)
        return "user", getattr(u, "id", None), getattr(u, "full_name", None), None
    if name == "hidden_user":
        return "hidden_user", None, getattr(origin, "sender_user_name", None), None
    if name == "chat":
        c = getattr(origin, "sender_chat", None)
        return "chat", getattr(c, "id", None), getattr(c, "title", None), getattr(origin, "message_id", None)
    if name == "channel":
        c = getattr(origin, "chat", None)
        return "channel", getattr(c, "id", None), getattr(c, "title", None), getattr(origin, "message_id", None)
    return "none", None, None, None


def _entities(msg: Any, attr: str) -> list[dict]:
    """把 aiogram MessageEntity 列表转为可入库的普通 dict。"""
    out: list[dict] = []
    for entity in getattr(msg, attr, None) or []:
        item: dict[str, Any] = {
            "type": getattr(entity, "type", None),
            "offset": getattr(entity, "offset", None),
            "length": getattr(entity, "length", None),
        }
        for key in ("url", "language", "custom_emoji_id"):
            value = getattr(entity, key, None)
            if value is not None:
                item[key] = value
        user = getattr(entity, "user", None)
        if user is not None:
            item["user_id"] = getattr(user, "id", None)
        out.append(item)
    return out


def _quote_text(msg: Any) -> str | None:
    quote = getattr(msg, "quote", None)
    text = getattr(quote, "text", None) if quote is not None else None
    if text:
        return text
    reply = getattr(msg, "reply_to_message", None)
    quote = getattr(reply, "quote", None) if reply is not None else None
    return getattr(quote, "text", None)


def _msg_link(username: str | None, chat_id: int, message_id: int | None) -> str | None:
    if message_id is None:
        return None
    if username:
        return f"https://t.me/{username}/{message_id}"
    internal = abs(chat_id) % 10**12
    return f"https://t.me/c/{internal}/{message_id}"


def from_aiogram(msg: Any, *, account_id: int, source: str = "forward") -> MessageData:
    fk, fid, fname, fmsg = _forward(msg)
    chat = getattr(msg, "chat", None)
    chat_id = getattr(chat, "id", 0)
    username = getattr(chat, "username", None)
    chat_title = (
        getattr(chat, "title", None)
        or getattr(chat, "full_name", None)
        or getattr(chat, "first_name", None)
    )
    message_id = getattr(msg, "message_id", None)
    date = getattr(msg, "date", None) or datetime.now(timezone.utc)
    reply = getattr(msg, "reply_to_message", None)
    reply_to_id = getattr(reply, "message_id", None) or getattr(msg, "reply_to_message_id", None)
    group_id = getattr(msg, "media_group_id", None)
    return MessageData(
        account_id=account_id,
        source=source,  # type: ignore[arg-type]
        tg_chat_id=chat_id,
        tg_message_id=message_id,
        sender_id=getattr(getattr(msg, "from_user", None), "id", None),
        sender_name=getattr(getattr(msg, "from_user", None), "full_name", None),
        forward_kind=fk,
        forward_id=fid,
        forward_name=fname,
        forward_message_id=fmsg,
        message_link=_msg_link(username, chat_id, message_id),
        content_type=_aiogram_content_type(msg),
        text=getattr(msg, "text", None),
        caption=getattr(msg, "caption", None),
        entities=_entities(msg, "entities"),
        caption_entities=_entities(msg, "caption_entities"),
        media_group_id=str(group_id) if group_id is not None else None,
        reply_to_message_id=reply_to_id,
        quote_text=_quote_text(msg),
        message_thread_id=getattr(msg, "message_thread_id", None),
        is_topic_message=bool(getattr(msg, "is_topic_message", False)),
        date=date,
        edit_date=getattr(msg, "edit_date", None),
        media=_aiogram_media(msg),
        raw=None,
        chat_type=getattr(chat, "type", None),
        chat_title=chat_title,
        chat_username=username,
    )


def _aiogram_content_type(msg: Any) -> ContentType:
    for field_name, ctype in (
        ("photo", "photo"), ("video", "video"), ("animation", "animation"),
        ("document", "document"), ("audio", "audio"), ("voice", "voice"),
        ("sticker", "sticker"), ("video_note", "video_note"),
    ):
        if getattr(msg, field_name, None):
            return ctype  # type: ignore[return-value]
    return "text"


def _file_fields(obj: Any) -> dict[str, Any]:
    return {
        "file_id": getattr(obj, "file_id", None),
        "file_unique_id": getattr(obj, "file_unique_id", None),
        "file_name": getattr(obj, "file_name", None),
        "mime": getattr(obj, "mime_type", None) or getattr(obj, "mime", None),
        "size": getattr(obj, "file_size", None),
        "width": getattr(obj, "width", None),
        "height": getattr(obj, "height", None),
        "duration": getattr(obj, "duration", None),
    }


def _thumb_file_id(obj: Any) -> str | None:
    """读取 Bot API 媒体对象附带的缩略图 file_id（无则 None）。"""
    thumbnail = getattr(obj, "thumbnail", None)
    if thumbnail is None:
        return None
    return getattr(thumbnail, "file_id", None)


def _aiogram_media(msg: Any) -> list[MediaRef]:
    """把 aiogram 消息的媒体映射为 MediaRef；含 Telegram 防剧透标记。"""
    spoiler = bool(getattr(msg, "has_media_spoiler", False))

    sticker = getattr(msg, "sticker", None)
    if sticker is not None:
        fmt = "tgs" if getattr(sticker, "is_animated", False) else (
            "webm" if getattr(sticker, "is_video", False) else "static"
        )
        return [MediaRef(
            kind="sticker",
            file_id=getattr(sticker, "file_id", None),
            thumb_file_id=_thumb_file_id(sticker),
            file_unique_id=getattr(sticker, "file_unique_id", None),
            width=getattr(sticker, "width", None),
            height=getattr(sticker, "height", None),
            sticker_format=fmt,
            sticker_emoji=getattr(sticker, "emoji", None),
            has_spoiler=spoiler,
        )]

    photo = getattr(msg, "photo", None)
    if photo:
        best = photo[-1]
        return [MediaRef(
            kind="photo",
            file_id=getattr(best, "file_id", None),
            file_unique_id=getattr(best, "file_unique_id", None),
            size=getattr(best, "file_size", None),
            width=getattr(best, "width", None),
            height=getattr(best, "height", None),
            has_spoiler=spoiler,
        )]

    for attr, kind in (
        ("video", "video"),
        ("animation", "animation"),
        ("document", "document"),
        ("audio", "audio"),
        ("voice", "voice"),
        ("video_note", "video_note"),
    ):
        obj = getattr(msg, attr, None)
        if obj is not None:
            fields = _file_fields(obj)
            fields["thumb_file_id"] = _thumb_file_id(obj)
            if kind == "video_note":
                side = getattr(obj, "length", None)
                fields["width"] = fields["height"] = side
            return [MediaRef(kind=kind, has_spoiler=spoiler, **fields)]
    return []
