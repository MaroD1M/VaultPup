"""安全观察：为非授权来源记录最小行为元数据。

约束（见 docs/15-product-and-security-plan.md）：

- 只保存判断所需的身份与行为信息：来源、事件类型、媒体数量/大小、正文长度等。
- **绝不保存**消息正文、caption、entities、媒体文件、缩略图、原始 JSON 或命令参数。
- 命令只记录识别出的命令名，不记录参数。
- 事件按来源聚合成一行，累加次数并更新最近时间。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, or_, select

from vaultpup.db.models import SecurityEvent
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

EVENT_TYPES = ("message", "command", "forward", "media", "start")
EVENT_STATUSES = ("observed", "ignored", "allowlisted", "denied")
_STATUS_LABELS = {
    "observed": "observed",
    "ignored": "ignored",
    "allowlisted": "allowlisted",
    "denied": "denied",
}

LARGE_MEDIA_BYTES = 20 * 1024 * 1024
BURST_THRESHOLD = 20
_MAX_EVENT_TYPES = 8


def _now() -> datetime:
    return datetime.now(timezone.utc)


def subject_key(kind: str, tg_id: int | None, username: str | None = None) -> str:
    if tg_id is not None:
        return f"{kind}:{tg_id}"
    if username:
        return f"{kind}:@{username.lstrip('@').lower()}"
    return f"{kind}:unknown"


def _merge_types(existing: str | None, incoming: str) -> str:
    parts = [p for p in (existing or "").split(",") if p]
    if incoming not in parts:
        parts.append(incoming)
    return ",".join(parts[:_MAX_EVENT_TYPES])


def _risk_flags(
    *,
    event_type: str,
    media_count: int,
    size_bytes: int,
    username: str | None,
    count: int,
) -> list[str]:
    flags: list[str] = []
    if event_type == "command":
        flags.append("command")
    if media_count > 0:
        flags.append("media")
    if size_bytes >= LARGE_MEDIA_BYTES:
        flags.append("large_media")
    if not username:
        flags.append("anonymous")
    if count >= BURST_THRESHOLD:
        flags.append("burst")
    return flags


def record_observation(
    kind: str,
    tg_id: int | None,
    *,
    tg_user_id: int | None = None,
    tg_chat_id: int | None = None,
    username: str | None = None,
    display_name: str | None = None,
    event_type: str = "message",
    command_name: str | None = None,
    content_type: str | None = None,
    media_count: int = 0,
    size_bytes: int = 0,
    text_length: int = 0,
    content_hash: str | None = None,
) -> int | None:
    """记录（或聚合）一条安全观察事件，返回行 id；失败返回 None。"""
    kind = kind if kind in ("user", "group", "channel") else "user"
    event_type = event_type if event_type in EVENT_TYPES else "message"
    key = subject_key(kind, tg_id, username)
    now = _now()
    try:
        with session_scope() as db:
            row = db.scalar(
                select(SecurityEvent).where(SecurityEvent.subject_key == key)
            )
            if row is None:
                initial_flags = _risk_flags(
                    event_type=event_type,
                    media_count=media_count,
                    size_bytes=size_bytes,
                    username=username,
                    count=1,
                )
                row = SecurityEvent(
                    subject_key=key,
                    kind=kind,
                    tg_user_id=tg_user_id if tg_user_id is not None else (
                        tg_id if kind == "user" else None
                    ),
                    tg_chat_id=tg_chat_id if tg_chat_id is not None else (
                        tg_id if kind in ("group", "channel") else None
                    ),
                    username=username,
                    display_name=display_name,
                    event_type=event_type,
                    event_types=event_type,
                    command_name=command_name if event_type == "command" else None,
                    content_type=content_type,
                    media_count=max(0, int(media_count)),
                    size_bytes=max(0, int(size_bytes)),
                    text_length=max(0, int(text_length)),
                    content_hash=content_hash,
                    risk_flags=",".join(initial_flags) or None,
                    status="observed",
                    count=1,
                    first_seen=now,
                    last_seen=now,
                )
                db.add(row)
                db.flush()
                return row.id

            row.last_seen = now
            row.count = int(row.count or 0) + 1
            row.event_type = event_type
            row.event_types = _merge_types(row.event_types, event_type)
            if username:
                row.username = username
            if display_name:
                row.display_name = display_name
            if command_name and event_type == "command":
                row.command_name = command_name
            if content_type:
                row.content_type = content_type
            row.media_count = max(int(row.media_count or 0), max(0, int(media_count)))
            row.size_bytes = max(int(row.size_bytes or 0), max(0, int(size_bytes)))
            row.text_length = max(int(row.text_length or 0), max(0, int(text_length)))
            if content_hash:
                row.content_hash = content_hash
            flags = set((row.risk_flags or "").split(","))
            flags.update(
                _risk_flags(
                    event_type=event_type,
                    media_count=int(row.media_count or 0),
                    size_bytes=int(row.size_bytes or 0),
                    username=row.username,
                    count=row.count,
                )
            )
            flags.discard("")
            row.risk_flags = ",".join(sorted(flags)) or None
            return row.id
    except Exception as exc:  # noqa: BLE001 - 观察失败不应影响入库主流程
        log.warning("security_observe_failed", error=str(exc), subject=key)
        return None


def _conditions(
    *,
    status: str | None = None,
    event_type: str | None = None,
    q: str | None = None,
    since: datetime | None = None,
) -> list:
    conditions = []
    if status:
        conditions.append(SecurityEvent.status == status)
    if event_type:
        conditions.append(SecurityEvent.event_type == event_type)
    term = (q or "").strip()
    if term:
        pattern = f"%{term}%"
        conditions.append(
            or_(
                SecurityEvent.display_name.ilike(pattern),
                SecurityEvent.username.ilike(pattern),
                SecurityEvent.command_name.ilike(pattern),
                SecurityEvent.event_type.ilike(pattern),
            )
        )
    if since is not None:
        conditions.append(SecurityEvent.last_seen >= since)
    return conditions


def list_events_page(
    limit: int = 50,
    *,
    offset: int = 0,
    status: str | None = None,
    event_type: str | None = None,
    q: str | None = None,
    days: int | None = None,
) -> tuple[list[SecurityEvent], int]:
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    since = None
    if days is not None and days > 0:
        since = _now() - timedelta(days=min(int(days), 3650))
    conditions = _conditions(status=status, event_type=event_type, q=q, since=since)
    with session_scope() as db:
        count_stmt = select(func.count()).select_from(SecurityEvent)
        page_stmt = select(SecurityEvent)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            page_stmt = page_stmt.where(*conditions)
        total = int(db.scalar(count_stmt) or 0)
        rows = list(
            db.scalars(
                page_stmt.order_by(SecurityEvent.last_seen.desc()).offset(offset).limit(limit)
            )
        )
        return rows, total


def list_events(limit: int = 50, **kwargs) -> list[SecurityEvent]:
    rows, _total = list_events_page(limit, **kwargs)
    return rows


def get_event(event_id: int) -> SecurityEvent | None:
    with session_scope() as db:
        return db.get(SecurityEvent, event_id)


def set_status(event_id: int, status: str) -> bool:
    if status not in EVENT_STATUSES:
        raise ValueError(f"非法安全事件状态: {status}")
    with session_scope() as db:
        row = db.get(SecurityEvent, event_id)
        if row is None:
            return False
        row.status = status
        return True


def delete_event(event_id: int) -> bool:
    with session_scope() as db:
        row = db.get(SecurityEvent, event_id)
        if row is None:
            return False
        db.delete(row)
        return True


def clear_events(*, status: str | None = None) -> int:
    with session_scope() as db:
        stmt = delete(SecurityEvent)
        if status:
            stmt = stmt.where(SecurityEvent.status == status)
        result = db.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)


def summary() -> dict:
    with session_scope() as db:
        rows = db.execute(
            select(SecurityEvent.status, func.count(), func.sum(SecurityEvent.count))
            .group_by(SecurityEvent.status)
        ).all()
        total = int(db.scalar(select(func.count()).select_from(SecurityEvent)) or 0)
        risk = int(
            db.scalar(
                select(func.count())
                .select_from(SecurityEvent)
                .where(SecurityEvent.status == "observed", SecurityEvent.risk_flags.is_not(None))
            )
            or 0
        )
    by_status = {status: {"sources": 0, "events": 0} for status in EVENT_STATUSES}
    for status, sources, events in rows:
        entry = by_status.setdefault(status, {"sources": 0, "events": 0})
        entry["sources"] = int(sources or 0)
        entry["events"] = int(events or 0)
    observed = by_status.get("observed", {"events": 0})
    return {
        "total_sources": total,
        "observed_sources": observed["sources"],
        "observed_events": observed["events"],
        "risk_sources": risk,
        "by_status": by_status,
    }


def cleanup(retention_days: int | None) -> int:
    """删除超过保留期的观察事件；``retention_days<=0`` 表示手动清理。"""
    if retention_days is None or retention_days <= 0:
        return 0
    cutoff = _now() - timedelta(days=int(retention_days))
    with session_scope() as db:
        result = db.execute(
            delete(SecurityEvent).where(SecurityEvent.last_seen < cutoff)
        )
        removed = int(getattr(result, "rowcount", 0) or 0)
    if removed:
        log.info("security_events_cleaned", removed=removed, retention_days=retention_days)
    return removed


def event_dict(row: SecurityEvent) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "tg_user_id": row.tg_user_id,
        "tg_chat_id": row.tg_chat_id,
        "username": row.username,
        "display_name": row.display_name,
        "event_type": row.event_type,
        "event_types": [t for t in (row.event_types or "").split(",") if t],
        "command_name": row.command_name,
        "content_type": row.content_type,
        "media_count": int(row.media_count or 0),
        "size_bytes": int(row.size_bytes or 0),
        "text_length": int(row.text_length or 0),
        "risk_flags": [f for f in (row.risk_flags or "").split(",") if f],
        "status": row.status,
        "count": int(row.count or 0),
        "first_seen": row.first_seen,
        "last_seen": row.last_seen,
    }
