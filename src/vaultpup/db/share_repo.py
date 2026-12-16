"""只读分享链接数据访问：创建、列表、撤销、解析与媒体鉴权。

所有函数都在单个 ``session_scope`` 内完成，避免 SQLite 嵌套事务。对外只返回
JSON 友好的字典，不暴露 ``blob_path``/``thumb_path`` 等内部路径。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from vaultpup.db.models import (
    Folder,
    LocalThreadAttachment,
    LocalThreadMessage,
    Media,
    Message,
    MessageFolder,
    ShareLink,
    utcnow,
)
from vaultpup.db.session import session_scope
from vaultpup.web.serialize import message_dict

SCOPE_TYPES = {"message", "folder", "local_message"}
MAX_EXPIRES_SECONDS = 365 * 24 * 3600
FOLDER_MESSAGE_LIMIT = 200
PASSWORD_MIN_LEN = 6
PASSWORD_MAX_LEN = 128
SHARE_COOKIE_TTL = 24 * 3600


class ShareLocked(Exception):
    """分享需要密码或密码错误。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite 读回的时间可能丢失时区，统一按 UTC 处理。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_scope(scope_type: Any, scope_id: Any) -> tuple[str, int]:
    if scope_type not in SCOPE_TYPES:
        raise ValueError("scope_type 必须是 message、folder 或 local_message")
    if isinstance(scope_id, bool) or not isinstance(scope_id, int):
        raise ValueError("scope_id 必须是整数")
    return scope_type, scope_id


def _normalize_expires(expires_in: Any) -> int | None:
    if expires_in is None:
        return None
    if isinstance(expires_in, bool) or not isinstance(expires_in, int):
        raise ValueError("expires_in 必须是整数秒")
    if expires_in < 1 or expires_in > MAX_EXPIRES_SECONDS:
        raise ValueError("expires_in 必须在 1 秒到 365 天之间")
    return expires_in


def _link_dict(link: ShareLink) -> dict[str, Any]:
    return {
        "token": link.token,
        "scope_type": link.scope_type,
        "scope_id": link.scope_id,
        "expires_at": _iso(link.expires_at),
        "created_at": _iso(link.created_at),
        "password_protected": bool(link.password_hash),
        "view_count": int(link.view_count or 0),
        "last_viewed_at": _iso(link.last_viewed_at),
    }


def _password_hash(value: str) -> str:
    from vaultpup.web.auth import hash_password

    return hash_password(value)


def _password_ok(value: str, stored: str | None) -> bool:
    if not stored:
        return True
    from vaultpup.web.auth import verify_password

    return verify_password(value, stored)


def _cookie_secret() -> bytes:
    from vaultpup.settings.service import get_settings_service

    svc = get_settings_service()
    secret = svc.get_secret("session_secret")
    if not secret:
        secret = secrets.token_urlsafe(48)
        svc.set_secret("session_secret", secret)
    return secret.encode("utf-8")


def _access_cookie(
    token: str,
    password_hash: str | None,
    issued_at: int | None = None,
) -> str:
    issued = int(issued_at if issued_at is not None else time.time())
    raw = f"{token}:{password_hash or ''}:{issued}".encode("utf-8")
    sig = hmac.new(_cookie_secret(), raw, hashlib.sha256).hexdigest()[:32]
    return f"{issued}.{sig}"


def _access_cookie_valid(
    token: str,
    password_hash: str | None,
    cookie: str | None,
) -> bool:
    if not cookie or "." not in cookie:
        return False
    issued_raw, sig = cookie.split(".", 1)
    try:
        issued = int(issued_raw)
    except ValueError:
        return False
    now = int(time.time())
    if issued > now + 300 or now - issued > SHARE_COOKIE_TTL:
        return False
    raw = f"{token}:{password_hash or ''}:{issued}".encode("utf-8")
    expected = hmac.new(_cookie_secret(), raw, hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(sig, expected)


def share_cookie_name(token: str) -> str:
    return f"vaultpup_share_{token}"


def access_cookie_value(token: str, password_hash: str | None) -> str:
    return _access_cookie(token, password_hash)


def access_cookie_for(token: Any) -> str | None:
    if not token or not isinstance(token, str):
        return None
    with session_scope() as db:
        link = db.get(ShareLink, token)
        if link is None or not link.password_hash:
            return None
        return _access_cookie(token, link.password_hash)


def _valid_link(db: Session, token: Any) -> ShareLink | None:
    if not token or not isinstance(token, str):
        return None
    link = db.get(ShareLink, token)
    if link is None:
        return None
    expires_at = _as_utc(link.expires_at)
    if expires_at is not None and expires_at <= utcnow():
        return None
    return link


def _local_kind(mime: str | None) -> str:
    value = (mime or "").lower()
    if value.startswith("image/"):
        return "photo"
    if value.startswith("video/"):
        return "video"
    if value.startswith("audio/"):
        return "voice"
    return "document"


def _local_message_payload(db: Session, message: LocalThreadMessage) -> dict[str, Any]:
    from vaultpup.db import users

    user = users.get_primary()
    author = (
        (user.display_name or user.username)
        if user is not None
        else (message.author or None)
    )
    attachments = []
    for item in message.attachments:
        attachments.append(
            {
                "id": item.id,
                "kind": _local_kind(item.mime),
                "status": "ready",
                "has_spoiler": False,
                "width": None,
                "height": None,
                "duration": None,
                "mime": item.mime,
                "file_name": item.file_name,
                "size_bytes": item.size_bytes,
                "sticker_format": None,
                "has_thumb": bool(item.thumb_path),
                "url": None,
                "thumb_url": None,
            }
        )
    return {
        "id": message.id,
        "tg_chat_id": 0,
        "content_type": "text" if message.text else "document",
        "text": message.text,
        "caption": None,
        "entities": [],
        "caption_entities": [],
        "media_group_id": None,
        "reply_to_message_id": message.reply_to_id,
        "quote_text": message.reply_snapshot,
        "message_thread_id": None,
        "is_topic_message": False,
        "date": _iso(message.created_at),
        "sender_id": None,
        "sender_name": author,
        "forward_kind": "none",
        "forward_name": None,
        "message_link": None,
        "media": attachments,
    }


def create_share(
    scope_type: Any, scope_id: Any, expires_in: Any = None, password: Any = None
) -> dict[str, Any]:
    scope_type, scope_id = _normalize_scope(scope_type, scope_id)
    expires_in = _normalize_expires(expires_in)
    if password is not None and not isinstance(password, str):
        raise ValueError("password 必须是字符串")
    password = (password or "").strip()
    if password and len(password) < PASSWORD_MIN_LEN:
        raise ValueError(f"password 至少 {PASSWORD_MIN_LEN} 个字符")
    if password and len(password) > PASSWORD_MAX_LEN:
        raise ValueError(f"password 不能超过 {PASSWORD_MAX_LEN} 个字符")

    with session_scope() as db:
        if scope_type == "message":
            if db.get(Message, scope_id) is None:
                raise LookupError("消息不存在")
        elif scope_type == "local_message":
            if db.get(LocalThreadMessage, scope_id) is None:
                raise LookupError("本地消息不存在")
        else:
            if db.get(Folder, scope_id) is None:
                raise LookupError("文件夹不存在")

        expires_at = utcnow() + timedelta(seconds=expires_in) if expires_in is not None else None
        link = ShareLink(
            token=secrets.token_urlsafe(32),
            scope_type=scope_type,
            scope_id=scope_id,
            expires_at=expires_at,
            password_hash=_password_hash(password) if password else None,
        )
        db.add(link)
        db.flush()
        return _link_dict(link)


def list_shares() -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.scalars(
            select(ShareLink).order_by(ShareLink.created_at.desc(), ShareLink.token)
        )
        return [_link_dict(link) for link in rows]


def revoke_share(token: Any) -> bool:
    if not token or not isinstance(token, str):
        return False
    with session_scope() as db:
        link = db.get(ShareLink, token)
        if link is None:
            return False
        db.delete(link)
        return True


def revoke_shares(tokens: list[str]) -> int:
    if not tokens:
        return 0
    with session_scope() as db:
        rows = list(db.scalars(select(ShareLink).where(ShareLink.token.in_(tokens))))
        for link in rows:
            db.delete(link)
        return len(rows)


def record_view(token: Any) -> None:
    if not token or not isinstance(token, str):
        return
    with session_scope() as db:
        link = _valid_link(db, token)
        if link is None:
            return
        link.view_count = int(link.view_count or 0) + 1
        link.last_viewed_at = utcnow()


def resolve_share(token: Any, password: str | None = None) -> dict[str, Any] | None:
    with session_scope() as db:
        link = _valid_link(db, token)
        if link is None:
            return None
        if link.password_hash and not _password_ok(password or "", link.password_hash):
            raise ShareLocked("需要访问密码")

        if link.scope_type == "message":
            message = db.scalar(
                select(Message)
                .options(selectinload(Message.media))
                .where(Message.id == link.scope_id, Message.is_deleted.is_(False))
            )
            if message is None:
                return None
            messages = [message_dict(message)]
        elif link.scope_type == "folder":
            if db.get(Folder, link.scope_id) is None:
                return None
            rows = db.scalars(
                select(Message)
                .join(MessageFolder, MessageFolder.message_id == Message.id)
                .options(selectinload(Message.media))
                .where(MessageFolder.folder_id == link.scope_id, Message.is_deleted.is_(False))
                .order_by(Message.date.desc(), Message.id.desc())
                .limit(FOLDER_MESSAGE_LIMIT)
            )
            messages = [message_dict(message) for message in rows]
        elif link.scope_type == "local_message":
            local_message = db.scalar(
                select(LocalThreadMessage)
                .options(selectinload(LocalThreadMessage.attachments))
                .where(LocalThreadMessage.id == link.scope_id)
            )
            if local_message is None:
                return None
            messages = [_local_message_payload(db, local_message)]
        else:
            return None

        return {
            "scope_type": link.scope_type,
            "scope_id": link.scope_id,
            "expires_at": _iso(link.expires_at),
            "password_protected": bool(link.password_hash),
            "view_count": int(link.view_count or 0),
            "messages": messages,
        }


def share_media(
    token: Any, media_id: Any, cookie: str | None = None
) -> Media | LocalThreadAttachment | None:
    if isinstance(media_id, bool) or not isinstance(media_id, int):
        return None
    with session_scope() as db:
        link = _valid_link(db, token)
        if link is None:
            return None
        if link.password_hash and not _access_cookie_valid(
            token, link.password_hash, cookie
        ):
            raise ShareLocked("需要访问密码")

        if link.scope_type == "message":
            media = db.scalar(
                select(Media)
                .join(Message, Message.id == Media.message_id)
                .where(
                    Media.id == media_id,
                    Media.message_id == link.scope_id,
                    Message.is_deleted.is_(False),
                )
            )
        elif link.scope_type == "folder":
            media = db.scalar(
                select(Media)
                .join(Message, Message.id == Media.message_id)
                .join(MessageFolder, MessageFolder.message_id == Media.message_id)
                .where(
                    Media.id == media_id,
                    MessageFolder.folder_id == link.scope_id,
                    Message.is_deleted.is_(False),
                )
            )
        elif link.scope_type == "local_message":
            attachment = db.get(LocalThreadAttachment, media_id)
            if attachment is None or attachment.message_id != link.scope_id:
                return None
            return attachment
        else:
            return None
        return media
