"""概览首页聚合数据构建。"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, select

from vaultpup.config import get_settings
from vaultpup.db.models import Chat, Media, Message, PendingRequest
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger
from vaultpup.settings.botapi_manager import OFFICIAL_DOWNLOAD_LIMIT_MB, get_manager
from vaultpup.settings.service import get_settings_service
from vaultpup.sync import queue as job_queue

log = get_logger(__name__)

T = TypeVar("T")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _safe(label: str, fallback: T, func: Callable[[], T]) -> T:
    try:
        return func()
    except Exception as exc:  # noqa: BLE001
        log.warning("overview_block_failed", block=label, error=str(exc))
        return fallback


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _day_bounds(now: datetime, tz_name: str) -> tuple[datetime, datetime]:
    zone: Any
    try:
        zone = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        zone = timezone.utc
    local = now.astimezone(zone)
    start_local = datetime.combine(local.date(), time.min, tzinfo=zone)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _summary(start: datetime, end: datetime) -> dict[str, Any]:
    active = Message.is_deleted.is_(False)
    in_today = and_(Message.date >= start, Message.date < end)
    with session_scope() as db:
        messages, sources, today_messages = db.execute(
            select(
                func.count(Message.id),
                func.count(func.distinct(Message.tg_chat_id)),
                func.coalesce(func.sum(case((in_today, 1), else_=0)), 0),
            ).where(active)
        ).one()
        media, today_media = db.execute(
            select(
                func.count(Media.id),
                func.coalesce(func.sum(case((in_today, 1), else_=0)), 0),
            )
            .select_from(Media)
            .join(Message, Media.message_id == Message.id)
            .where(active)
        ).one()
    return {
        "totals": {
            "messages": int(messages or 0),
            "media": int(media or 0),
            "sources": int(sources or 0),
        },
        "today": {
            "messages": int(today_messages or 0),
            "media": int(today_media or 0),
        },
    }


def _recent_messages(limit: int = 5) -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.execute(
            select(
                Message.id,
                Message.tg_chat_id,
                Message.content_type,
                Message.text,
                Message.caption,
                Message.date,
                Message.sender_name,
            )
            .where(Message.is_deleted.is_(False))
            .order_by(Message.date.desc(), Message.id.desc())
            .limit(limit)
        ).all()
    return [
        {
            "id": int(row.id),
            "tg_chat_id": row.tg_chat_id,
            "content_type": row.content_type,
            "text": row.text,
            "caption": row.caption,
            "date": _iso(row.date),
            "sender_name": row.sender_name,
        }
        for row in rows
    ]


def _top_sources(limit: int = 5) -> list[dict[str, Any]]:
    media_bytes = func.coalesce(func.sum(Media.size_bytes), 0)
    message_count = func.count(func.distinct(Message.id))
    stmt = (
        select(
            Message.tg_chat_id,
            func.max(Chat.title).label("title"),
            message_count.label("message_count"),
            func.count(Media.id).label("media_count"),
            media_bytes.label("media_bytes"),
            func.max(Message.date).label("last_date"),
        )
        .select_from(Message)
        .outerjoin(Media, Media.message_id == Message.id)
        .outerjoin(
            Chat,
            and_(
                Chat.account_id == Message.account_id,
                Chat.tg_chat_id == Message.tg_chat_id,
            ),
        )
        .where(Message.is_deleted.is_(False))
        .group_by(Message.tg_chat_id)
        .order_by(message_count.desc(), media_bytes.desc(), Message.tg_chat_id.asc())
        .limit(limit)
    )
    with session_scope() as db:
        rows = db.execute(stmt).all()
    return [
        {
            "tg_chat_id": row.tg_chat_id,
            "title": row.title,
            "message_count": int(row.message_count or 0),
            "media_count": int(row.media_count or 0),
            "media_bytes": int(row.media_bytes or 0),
            "last_date": _iso(row.last_date),
        }
        for row in rows
    ]


def _storage(backups: list[dict[str, Any]]) -> dict[str, Any]:
    from vaultpup.web.system_routes import _db_bytes, _dir_stats, _disk_usage

    settings = get_settings()
    db_bytes = _db_bytes(settings.resolved_db_path)
    media_bytes, media_files = _dir_stats(settings.media_dir)
    disk = _disk_usage(settings.data_dir)
    return {
        "db_bytes": db_bytes,
        "media_bytes": media_bytes,
        "media_files": media_files,
        "backups_bytes": sum(int(item.get("size", 0)) for item in backups),
        "backups_count": len(backups),
        "disk_total": disk["total"] if disk else None,
        "disk_free": disk["free"] if disk else None,
    }


def _backups() -> list[dict[str, Any]]:
    from vaultpup.web.system_routes import _backup_items

    return _backup_items()


def _pending_count() -> int:
    with session_scope() as db:
        pending = db.scalar(
            select(func.count())
            .select_from(PendingRequest)
            .where(PendingRequest.status == "pending")
        )
    return int(pending or 0)


def _access() -> dict[str, Any]:
    mode = _safe("access.mode", "personal", lambda: get_settings_service().get_access_mode())
    pending = _safe("access.pending", 0, _pending_count)
    return {"pending": pending, "mode": mode}


def _jobs() -> dict[str, int]:
    stats = job_queue.stats()
    pending = int(stats.get("pending", 0) or 0)
    running = int(stats.get("running", 0) or 0)
    done = int(stats.get("done", 0) or 0)
    failed = int(stats.get("failed", 0) or 0)
    return {
        "pending": pending,
        "running": running,
        "done": done,
        "failed": failed,
        "total": sum(int(value or 0) for value in stats.values()),
    }


def _bot() -> dict[str, Any]:
    manager = get_manager()
    configured = bool(get_settings_service().get_bot_credentials().get("bot_token"))
    fallback = bool(manager.is_official_fallback())
    return {
        "configured": configured,
        "running": bool(manager.is_running()),
        "mode": str(manager.mode()),
        "download_limit_mb": OFFICIAL_DOWNLOAD_LIMIT_MB if fallback else None,
    }


def _backup(backups: list[dict[str, Any]]) -> dict[str, Any]:
    service = get_settings_service()
    return {
        "last_success_at": service.get_state("last_backup_at"),
        "last_error": service.get_state("last_backup_error") or None,
        "count": len(backups),
        "bytes": sum(int(item.get("size", 0)) for item in backups),
    }


def build_overview(now: datetime | None = None) -> dict[str, Any]:
    moment = _as_utc(now) if now is not None else datetime.now(timezone.utc)
    tz_name = _safe("timezone", "UTC", lambda: get_settings_service().get_timezone())
    start, end = _day_bounds(moment, tz_name)
    summary = _safe(
        "summary",
        {
            "totals": {"messages": 0, "media": 0, "sources": 0},
            "today": {"messages": 0, "media": 0},
        },
        lambda: _summary(start, end),
    )
    empty: list[dict[str, Any]] = []
    backups = _safe("backups", empty, _backups)
    return {
        "generated_at": moment.isoformat(),
        "totals": summary["totals"],
        "today": summary["today"],
        "storage": _safe(
            "storage",
            {
                "db_bytes": 0,
                "media_bytes": 0,
                "media_files": 0,
                "backups_bytes": 0,
                "backups_count": 0,
                "disk_total": None,
                "disk_free": None,
            },
            lambda: _storage(backups),
        ),
        "access": _safe(
            "access", {"pending": 0, "mode": "personal"}, _access
        ),
        "jobs": _safe(
            "jobs",
            {"pending": 0, "running": 0, "done": 0, "failed": 0, "total": 0},
            _jobs,
        ),
        "bot": _safe(
            "bot",
            {"configured": False, "running": False, "mode": "stopped", "download_limit_mb": None},
            _bot,
        ),
        "backup": _safe(
            "backup",
            {"last_success_at": None, "last_error": None, "count": 0, "bytes": 0},
            lambda: _backup(backups),
        ),
        "recent_messages": _safe("recent_messages", empty, _recent_messages),
        "top_sources": _safe("top_sources", empty, _top_sources),
    }
