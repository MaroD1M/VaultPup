"""缓存头像的库表存取：get / upsert / fail / expire。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from vaultpup.db.models import Avatar
from vaultpup.db.session import session_scope

TTL = timedelta(days=7)
KINDS = ("chat", "user")

_UNSET = object()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get(kind: str, tg_id: int) -> Avatar | None:
    with session_scope() as db:
        return db.scalar(
            select(Avatar).where(Avatar.kind == kind, Avatar.tg_id == int(tg_id))
        )


def upsert(
    kind: str,
    tg_id: int,
    *,
    file_unique_id=_UNSET,
    blob_path=_UNSET,
    thumb_path=_UNSET,
    mime=_UNSET,
    size=_UNSET,
    fetched_at=_UNSET,
    expires_at=_UNSET,
    status=_UNSET,
    error=_UNSET,
) -> Avatar:
    """创建或更新一行头像缓存；未传入的字段保持不变。"""
    with session_scope() as db:
        row = db.scalar(
            select(Avatar).where(Avatar.kind == kind, Avatar.tg_id == int(tg_id))
        )
        if row is None:
            row = Avatar(kind=kind, tg_id=int(tg_id), status="pending")
            db.add(row)
            db.flush()

        values = {
            "file_unique_id": file_unique_id,
            "blob_path": blob_path,
            "thumb_path": thumb_path,
            "mime": mime,
            "size": size,
            "fetched_at": fetched_at,
            "expires_at": expires_at,
            "status": status,
            "error": error,
        }
        for field, value in values.items():
            if value is not _UNSET:
                setattr(row, field, value)
        db.flush()
        return row


def mark_ready(
    kind: str,
    tg_id: int,
    *,
    file_unique_id: str | None,
    blob_path: str,
    thumb_path: str | None,
    mime: str | None,
    size: int,
    now: datetime | None = None,
) -> Avatar:
    current = now or _now()
    return upsert(
        kind,
        tg_id,
        file_unique_id=file_unique_id,
        blob_path=blob_path,
        thumb_path=thumb_path,
        mime=mime,
        size=size,
        fetched_at=current,
        expires_at=current + TTL,
        status="ready",
        error=None,
    )


def fail(kind: str, tg_id: int, error: str) -> Avatar:
    """记录失败；已有可用文件时保留 ready，避免一次刷新失败丢失头像。"""
    with session_scope() as db:
        row = db.scalar(
            select(Avatar).where(Avatar.kind == kind, Avatar.tg_id == int(tg_id))
        )
        if row is None:
            row = Avatar(kind=kind, tg_id=int(tg_id), status="failed")
            db.add(row)
        if not (row.status == "ready" and row.blob_path):
            row.status = "failed"
            row.error = (error or "avatar unavailable")[:2000]
        db.flush()
        return row


def expire(now: datetime | None = None) -> int:
    """把已过期的 ready 行标记为 expired，返回变更行数。"""
    current = now or _now()
    with session_scope() as db:
        result = db.execute(
            update(Avatar)
            .where(
                Avatar.status == "ready",
                Avatar.expires_at.is_not(None),
                Avatar.expires_at <= current,
            )
            .values(status="expired")
        )
        return getattr(result, "rowcount", 0) or 0


def is_fresh(row: Avatar | None, now: datetime | None = None) -> bool:
    if row is None or row.status != "ready":
        return False
    if row.expires_at is None:
        return True
    value = row.expires_at
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value > (now or _now())


def list_refreshable(limit: int = 100) -> list[Avatar]:
    """返回可重新抓取的过期/待处理行（不含 ready 与失败）。"""
    with session_scope() as db:
        return list(
            db.scalars(
                select(Avatar)
                .where(Avatar.status.in_(("expired", "pending")))
                .order_by(Avatar.tg_id)
                .limit(max(1, int(limit)))
            )
        )
