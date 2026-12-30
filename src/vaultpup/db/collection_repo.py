"""本地会话收集链接：管理 CRUD 与公开匿名提交（只写不读）。"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update

from vaultpup.db.models import (
    CollectionLink,
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    utcnow,
)
from vaultpup.db.session import session_scope

MAX_EXPIRES_SECONDS = 365 * 24 * 3600
PASSWORD_MIN_LEN = 6
PASSWORD_MAX_LEN = 128
TITLE_MAX_LEN = 120
HINT_MAX_LEN = 500
DEFAULT_MAX_SUBMISSIONS = 200
MAX_SUBMISSIONS_CAP = 5000
DEFAULT_MAX_TOTAL_MB = 1024
MAX_TOTAL_MB_CAP = 102400


class CollectionLocked(Exception):
    """收集链接需要访问密码或密码错误。"""


class CollectionFull(Exception):
    """收集链接已达到提交次数或容量上限。"""


class CollectionUnavailable(Exception):
    """收集链接已暂停或过期。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clean_optional_text(value: Any, limit: int, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是字符串")
    text = value.strip()
    if not text:
        return None
    if len(text) > limit:
        raise ValueError(f"{field} 不能超过 {limit} 个字符")
    return text


def _normalize_expires(expires_in: Any) -> int | None:
    if expires_in is None:
        return None
    if isinstance(expires_in, bool) or not isinstance(expires_in, int):
        raise ValueError("expires_in 必须是整数秒")
    if expires_in < 1 or expires_in > MAX_EXPIRES_SECONDS:
        raise ValueError("expires_in 必须在 1 秒到 365 天之间")
    return expires_in


def _normalize_quota(value: Any, default: int, maximum: int, field: str) -> int | None:
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} 必须是整数")
    if value == 0:
        return None
    if value < 0 or value > maximum:
        raise ValueError(f"{field} 必须在 0 到 {maximum} 之间")
    return value


def _password_hash(value: str) -> str:
    from vaultpup.web.auth import hash_password

    return hash_password(value)


def _password_ok(value: str, stored: str | None) -> bool:
    if not stored:
        return True
    from vaultpup.web.auth import verify_password

    return verify_password(value, stored)


def _quota_full(link: CollectionLink) -> bool:
    if link.max_submissions is not None and int(link.submission_count or 0) >= link.max_submissions:
        return True
    if link.max_total_mb is not None:
        limit = link.max_total_mb * 1024 * 1024
        if int(link.submitted_bytes or 0) >= limit:
            return True
    return False


def _link_status(link: CollectionLink, now: datetime) -> str:
    expires_at = _as_utc(link.expires_at)
    if expires_at is not None and expires_at <= now:
        return "expired"
    if not link.enabled:
        return "paused"
    if _quota_full(link):
        return "full"
    return "active"


def _link_dict(link: CollectionLink, thread_title: str | None, now: datetime) -> dict[str, Any]:
    return {
        "token": link.token,
        "thread_id": link.thread_id,
        "thread_title": thread_title,
        "title": link.title,
        "hint": link.hint,
        "password_protected": bool(link.password_hash),
        "expires_at": _iso(_as_utc(link.expires_at)),
        "created_at": _iso(_as_utc(link.created_at)),
        "enabled": bool(link.enabled),
        "status": _link_status(link, now),
        "allow_nickname": bool(link.allow_nickname),
        "max_submissions": link.max_submissions,
        "max_total_mb": link.max_total_mb,
        "submission_count": int(link.submission_count or 0),
        "submitted_bytes": int(link.submitted_bytes or 0),
        "last_submitted_at": _iso(_as_utc(link.last_submitted_at)),
    }


def create_collection_link(
    thread_id: Any,
    *,
    title: Any = None,
    hint: Any = None,
    expires_in: Any = None,
    password: Any = None,
    max_submissions: Any = DEFAULT_MAX_SUBMISSIONS,
    max_total_mb: Any = DEFAULT_MAX_TOTAL_MB,
    allow_nickname: Any = True,
) -> dict[str, Any]:
    if isinstance(thread_id, bool) or not isinstance(thread_id, int):
        raise ValueError("thread_id 必须是整数")
    if password is not None and not isinstance(password, str):
        raise ValueError("password 必须是字符串")
    password = (password or "").strip()
    if password and len(password) < PASSWORD_MIN_LEN:
        raise ValueError(f"password 至少 {PASSWORD_MIN_LEN} 个字符")
    if password and len(password) > PASSWORD_MAX_LEN:
        raise ValueError(f"password 不能超过 {PASSWORD_MAX_LEN} 个字符")
    if not isinstance(allow_nickname, bool):
        raise ValueError("allow_nickname 必须是布尔值")
    expires_in = _normalize_expires(expires_in)
    max_submissions = _normalize_quota(
        max_submissions, DEFAULT_MAX_SUBMISSIONS, MAX_SUBMISSIONS_CAP, "max_submissions"
    )
    max_total_mb = _normalize_quota(
        max_total_mb, DEFAULT_MAX_TOTAL_MB, MAX_TOTAL_MB_CAP, "max_total_mb"
    )
    title_text = _clean_optional_text(title, TITLE_MAX_LEN, "title")
    hint_text = _clean_optional_text(hint, HINT_MAX_LEN, "hint")

    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None or thread.is_deleted:
            raise LookupError("本地会话不存在")
        now = utcnow()
        existing = db.scalars(
            select(CollectionLink).where(CollectionLink.thread_id == thread_id)
        ).all()
        for item in existing:
            expires_at = _as_utc(item.expires_at)
            if expires_at is None or expires_at > now:
                raise ValueError("该本地会话已有收集链接，请先撤销原链接")
        link = CollectionLink(
            token=secrets.token_urlsafe(32),
            thread_id=thread_id,
            title=title_text,
            hint=hint_text,
            password_hash=_password_hash(password) if password else None,
            expires_at=now + timedelta(seconds=expires_in) if expires_in is not None else None,
            enabled=True,
            allow_nickname=allow_nickname,
            max_submissions=max_submissions,
            max_total_mb=max_total_mb,
            submission_count=0,
            submitted_bytes=0,
            created_at=now,
        )
        db.add(link)
        db.flush()
        return _link_dict(link, thread.title, now)


def list_collection_links(thread_id: int | None = None) -> dict[str, Any]:
    if thread_id is not None and (
        isinstance(thread_id, bool) or not isinstance(thread_id, int) or thread_id <= 0
    ):
        raise ValueError("thread_id 必须为正整数")
    now = utcnow()
    with session_scope() as db:
        stmt = select(CollectionLink, LocalThread.title).join(
            LocalThread, LocalThread.id == CollectionLink.thread_id
        ).where(LocalThread.is_deleted.is_(False))
        if thread_id is not None:
            stmt = stmt.where(CollectionLink.thread_id == thread_id)
        rows = db.execute(
            stmt.order_by(CollectionLink.created_at.desc(), CollectionLink.token)
        ).all()
        items = [_link_dict(link, title, now) for link, title in rows]
    return {
        "items": items,
        "summary": {
            "total": len(items),
            "active": sum(1 for item in items if item["status"] == "active"),
            "submissions": sum(int(item["submission_count"] or 0) for item in items),
        },
    }


def set_collection_enabled(token: Any, enabled: Any) -> dict[str, Any] | None:
    if not token or not isinstance(token, str):
        return None
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    now = utcnow()
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        if link is None:
            return None
        link.enabled = enabled
        thread = db.get(LocalThread, link.thread_id)
        db.flush()
        return _link_dict(link, thread.title if thread is not None else None, now)


def delete_collection_link(token: Any) -> bool:
    if not token or not isinstance(token, str):
        return False
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        if link is None:
            return False
        db.delete(link)
        return True


def delete_collection_links(tokens: list[str]) -> int:
    if not tokens:
        return 0
    with session_scope() as db:
        rows = list(db.scalars(select(CollectionLink).where(CollectionLink.token.in_(tokens))))
        for link in rows:
            db.delete(link)
        return len(rows)


def resolve_public_collection(token: Any, password: str | None = None) -> dict[str, Any] | None:
    if not token or not isinstance(token, str):
        return None
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        if link is None:
            return None
        now = utcnow()
        status = _link_status(link, now)
        if status in ("expired", "paused"):
            return None
        if link.password_hash and not _password_ok(password or "", link.password_hash):
            raise CollectionLocked("需要访问密码")
        if status == "full":
            raise CollectionFull("收集链接已达到提交上限")
        thread = db.get(LocalThread, link.thread_id)
        if thread is None or thread.is_deleted:
            return None
        return {
            "token": link.token,
            "thread_id": link.thread_id,
            "title": link.title,
            "hint": link.hint,
            "password_protected": bool(link.password_hash),
            "expires_at": _iso(_as_utc(link.expires_at)),
            "allow_nickname": bool(link.allow_nickname),
            "max_submissions": link.max_submissions,
            "max_total_mb": link.max_total_mb,
            "submission_count": int(link.submission_count or 0),
            "submitted_bytes": int(link.submitted_bytes or 0),
        }


def commit_collection_submission(
    token: Any,
    *,
    password: str | None,
    text: str | None,
    author: str | None,
    attachments: list[LocalThreadAttachment],
    byte_count: int,
) -> dict[str, Any] | None:
    if not token or not isinstance(token, str):
        return None
    now = utcnow()
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        if link is None:
            return None
        status = _link_status(link, now)
        if status in ("expired", "paused"):
            raise CollectionUnavailable("收集链接不可用")
        if link.password_hash and not _password_ok(password or "", link.password_hash):
            raise CollectionLocked("需要访问密码")
        if status == "full":
            raise CollectionFull("收集链接已达到提交上限")
        thread = db.get(LocalThread, link.thread_id)
        if thread is None or thread.is_deleted:
            return None

        conditions = [
            CollectionLink.token == token,
            CollectionLink.enabled.is_(True),
        ]
        if link.max_submissions is not None:
            conditions.append(CollectionLink.submission_count < link.max_submissions)
        if link.max_total_mb is not None:
            conditions.append(
                CollectionLink.submitted_bytes + byte_count <= link.max_total_mb * 1024 * 1024
            )
        result = db.execute(
            update(CollectionLink)
            .where(*conditions)
            .values(
                submission_count=CollectionLink.submission_count + 1,
                submitted_bytes=CollectionLink.submitted_bytes + byte_count,
                last_submitted_at=now,
            )
        )
        if int(getattr(result, "rowcount", 0) or 0) != 1:
            raise CollectionFull("收集链接已达到提交上限")

        message = LocalThreadMessage(
            thread_id=link.thread_id,
            author=author or None,
            origin="collection",
            collection_token=token,
            text=text or None,
            created_at=now,
            updated_at=now,
            attachments=attachments,
        )
        thread.updated_at = now
        db.add(message)
        db.flush()
        return {
            "id": message.id,
            "thread_id": link.thread_id,
            "created_at": _iso(now),
        }
