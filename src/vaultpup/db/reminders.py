"""提醒数据访问层：创建、列出、删除、到期查询与标记已发送。

与其它 repo 一致，每个函数只使用一个 ``session_scope``，业务层一次调用即可
保证原子性。时间统一按 UTC 存储，ISO 字符串输出时补齐时区。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from vaultpup.db.models import Message, Reminder, utcnow
from vaultpup.db.session import session_scope

SUMMARY_LIMIT = 200
STATUSES = ("pending", "sent", "all")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError("提醒时间不能为空")
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError("提醒时间格式无效") from exc
    else:
        raise ValueError("提醒时间格式无效")
    return _as_utc(parsed)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _as_utc(value).isoformat()


def _truncate(value: str | None) -> str | None:
    if not value:
        return value
    text = str(value)
    return text if len(text) <= SUMMARY_LIMIT else text[:SUMMARY_LIMIT] + "…"


def _message_summary(message: Message) -> dict[str, Any]:
    return {
        "id": message.id,
        "date": _iso(message.date),
        "text": _truncate(message.text),
        "caption": _truncate(message.caption),
        "message_link": message.message_link,
    }


def _reminder_dict(reminder: Reminder, message: Message | None) -> dict[str, Any]:
    return {
        "id": reminder.id,
        "message_id": reminder.message_id,
        "remind_at": _iso(reminder.remind_at),
        "sent_at": _iso(reminder.sent_at),
        "created_at": _iso(reminder.created_at),
        "message": _message_summary(message) if message is not None else None,
    }


def _clamp_limit(limit: Any) -> int:
    try:
        parsed = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit 必须是整数") from exc
    return max(1, min(parsed, 200))


def create_reminder(message_id: int, remind_at: Any) -> dict[str, Any]:
    """校验消息与时间后创建提醒；时间需不早于 now-60s。"""
    when = _parse_datetime(remind_at)
    if when < utcnow() - timedelta(seconds=60):
        raise ValueError("提醒时间不能早于当前时间")
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise LookupError("消息不存在")
        reminder = Reminder(message_id=message_id, remind_at=when)
        db.add(reminder)
        db.flush()
        return _reminder_dict(reminder, message)


def list_reminders(status: str = "pending", limit: int = 100) -> list[dict[str, Any]]:
    if status not in STATUSES:
        raise ValueError("status 必须是 pending/sent/all")
    bounded = _clamp_limit(limit)
    with session_scope() as db:
        stmt = (
            select(Reminder)
            .join(Message, Message.id == Reminder.message_id)
            .options(selectinload(Reminder.message))
            .where(Message.is_deleted.is_(False))
        )
        if status == "pending":
            stmt = stmt.where(Reminder.sent_at.is_(None)).order_by(
                Reminder.remind_at.asc(), Reminder.id.asc()
            )
        elif status == "sent":
            stmt = stmt.where(Reminder.sent_at.is_not(None)).order_by(
                Reminder.sent_at.desc(), Reminder.id.desc()
            )
        else:
            stmt = stmt.order_by(Reminder.created_at.desc(), Reminder.id.desc())
        stmt = stmt.limit(bounded)
        return [_reminder_dict(row, row.message) for row in db.scalars(stmt).unique()]


def delete_reminder(reminder_id: int) -> bool:
    with session_scope() as db:
        reminder = db.get(Reminder, reminder_id)
        if reminder is None:
            raise LookupError("提醒不存在")
        db.delete(reminder)
        return True


def delete_reminders(reminder_ids: list[int]) -> int:
    if not reminder_ids:
        return 0
    with session_scope() as db:
        existing = list(db.scalars(select(Reminder.id).where(Reminder.id.in_(reminder_ids))))
        if not existing:
            return 0
        db.execute(delete(Reminder).where(Reminder.id.in_(existing)))
        return len(existing)


def due_reminders(now: Any = None, limit: int = 50) -> list[dict[str, Any]]:
    when = _parse_datetime(now) if now is not None else utcnow()
    bounded = _clamp_limit(limit)
    with session_scope() as db:
        stmt = (
            select(Reminder)
            .join(Message, Message.id == Reminder.message_id)
            .options(selectinload(Reminder.message))
            .where(
                Reminder.sent_at.is_(None),
                Reminder.remind_at <= when,
                Message.is_deleted.is_(False),
            )
            .order_by(Reminder.remind_at.asc(), Reminder.id.asc())
            .limit(bounded)
        )
        return [_reminder_dict(row, row.message) for row in db.scalars(stmt).unique()]


def mark_sent(reminder_id: int) -> bool:
    with session_scope() as db:
        reminder = db.get(Reminder, reminder_id)
        if reminder is None:
            return False
        if reminder.sent_at is None:
            reminder.sent_at = utcnow()
        return True
