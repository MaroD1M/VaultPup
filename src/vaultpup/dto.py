"""跨层数据契约（DTO）。所有接入源归一化为 MessageData 后再入库。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

SourceKind = Literal["forward"]
ForwardKind = Literal["user", "hidden_user", "chat", "channel", "none"]
ContentType = Literal[
    "text", "photo", "video", "animation", "document",
    "audio", "voice", "sticker", "video_note",
]


@dataclass(slots=True)
class MediaRef:
    kind: str
    file_id: str | None = None
    thumb_file_id: str | None = None  # Telegram 提供的缩略图 file_id
    file_unique_id: str | None = None
    file_name: str | None = None
    mime: str | None = None
    size: int | None = None
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    sticker_format: str | None = None  # static|webm|tgs
    sticker_emoji: str | None = None
    has_spoiler: bool = False  # Telegram 防剧透媒体


@dataclass(slots=True)
class MessageData:
    account_id: int
    source: SourceKind
    tg_chat_id: int
    tg_message_id: int | None = None
    sender_id: int | None = None
    sender_name: str | None = None
    forward_kind: ForwardKind = "none"
    forward_id: int | None = None
    forward_name: str | None = None
    forward_message_id: int | None = None
    message_link: str | None = None
    content_type: ContentType = "text"
    text: str | None = None
    caption: str | None = None
    entities: list[dict] = field(default_factory=list)
    caption_entities: list[dict] = field(default_factory=list)
    media_group_id: str | None = None
    reply_to_message_id: int | None = None
    quote_text: str | None = None
    message_thread_id: int | None = None
    is_topic_message: bool = False
    date: datetime | None = None
    edit_date: datetime | None = None
    is_deleted: bool = False
    media: list[MediaRef] = field(default_factory=list)
    raw: dict | None = None
    chat_type: str | None = None
    chat_title: str | None = None
    chat_username: str | None = None
