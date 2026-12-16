"""未知来源登记、审批与审计。审计写入同一事务，避免 SQLite 嵌套锁。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from vaultpup.db.models import AccessRule, AuditLog, PendingRequest
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)


def _audit_row(db: Session, action: str, *, actor: str | None = None,
               target: str | None = None, detail: str | None = None) -> None:
    db.add(AuditLog(actor=actor, action=action, target=target, detail=detail))


def audit(action: str, *, actor: str | None = None, target: str | None = None, detail: str | None = None) -> None:
    with session_scope() as db:
        _audit_row(db, action, actor=actor, target=target, detail=detail)


def cleanup_audit(retention_days: int | None) -> int:
    """按保留天数清理旧审计日志；<=0 表示保留/手动清理。"""
    if retention_days is None or retention_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(retention_days))
    with session_scope() as db:
        result = db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
        removed = int(getattr(result, "rowcount", 0) or 0)
    if removed:
        log.info("audit_log_cleaned", removed=removed, retention_days=retention_days)
    return removed


def observe(
    kind: str, tg_id: int | None, *, username: str | None = None,
    title: str | None = None, sample_message_id: int | None = None,
) -> int:
    return observe_ex(
        kind, tg_id, username=username, title=title,
        sample_message_id=sample_message_id,
    )[0]


def observe_ex(
    kind: str, tg_id: int | None, *, username: str | None = None,
    title: str | None = None, sample_message_id: int | None = None,
) -> tuple[int, bool]:
    """登记待审批来源，返回 ``(pending_id, created)``。"""
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        row = db.scalar(
            select(PendingRequest).where(
                PendingRequest.kind == kind,
                PendingRequest.tg_id == tg_id,
                PendingRequest.status == "pending",
            )
        )
        created = row is None
        if row is None:
            row = PendingRequest(
                kind=kind, tg_id=tg_id, username=username, title=title,
                sample_message_id=sample_message_id, first_seen=now, last_seen=now,
            )
            db.add(row)
            db.flush()
        else:
            row.last_seen = now
            if username:
                row.username = username
            if title:
                row.title = title
            if sample_message_id:
                row.sample_message_id = sample_message_id
        return row.id, created


def list_pending(limit: int = 100) -> list[PendingRequest]:
    with session_scope() as db:
        stmt = (
            select(PendingRequest)
            .where(PendingRequest.status == "pending")
            .order_by(PendingRequest.last_seen.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))


def approve(pending_id: int, *, actor: str | None = None, scope: str = "ingest") -> bool:
    with session_scope() as db:
        req = db.get(PendingRequest, pending_id)
        if req is None or req.status != "pending":
            return False
        req.status = "approved"
        req.handled_at = datetime.now(timezone.utc)
        exists = db.scalar(
            select(AccessRule).where(
                AccessRule.kind == req.kind,
                AccessRule.tg_id == req.tg_id,
                AccessRule.scope == scope,
            )
        )
        if exists is None:
            db.add(AccessRule(
                kind=req.kind, tg_id=req.tg_id, username=req.username,
                action="allow", scope=scope, title=req.title,
            ))
        else:
            exists.action = "allow"
            if req.username:
                exists.username = req.username
            if req.title:
                exists.title = req.title
        _audit_row(db, "access.approve", actor=actor,
                   target=f"{req.kind}:{req.tg_id}", detail=req.title)
        log.info("pending_approved", kind=req.kind, tg_id=req.tg_id)
        return True


def deny(pending_id: int, *, actor: str | None = None) -> bool:
    with session_scope() as db:
        req = db.get(PendingRequest, pending_id)
        if req is None or req.status != "pending":
            return False
        req.status = "denied"
        req.handled_at = datetime.now(timezone.utc)
        exists = db.scalar(
            select(AccessRule).where(
                AccessRule.kind == req.kind,
                AccessRule.tg_id == req.tg_id,
                AccessRule.scope == "ingest",
            )
        )
        if exists is None:
            db.add(AccessRule(
                kind=req.kind, tg_id=req.tg_id, username=req.username,
                action="deny", scope="ingest", title=req.title,
            ))
        else:
            exists.action = "deny"
            if req.username:
                exists.username = req.username
            if req.title:
                exists.title = req.title
        _audit_row(db, "access.deny", actor=actor, target=f"{req.kind}:{req.tg_id}", detail=req.title)
        return True


def add_rule(
    kind: str, tg_id: int | None, action: str, *, scope: str = "ingest",
    username: str | None = None, title: str | None = None, actor: str | None = None,
) -> int:
    with session_scope() as db:
        row = db.scalar(
            select(AccessRule).where(
                AccessRule.kind == kind, AccessRule.tg_id == tg_id, AccessRule.scope == scope
            )
        )
        if row is None:
            row = AccessRule(kind=kind, tg_id=tg_id, username=username, action=action,
                             scope=scope, title=title)
            db.add(row)
            db.flush()
        else:
            row.action = action
        _audit_row(db, f"access.rule.{action}", actor=actor,
                   target=f"{kind}:{tg_id}", detail=title)
        return row.id


def delete_rule(rule_id: int, *, actor: str | None = None) -> bool:
    with session_scope() as db:
        row = db.get(AccessRule, rule_id)
        if row is None:
            return False
        _audit_row(db, "access.rule.delete", actor=actor, target=f"{row.kind}:{row.tg_id}")
        db.delete(row)
        return True


def list_rules() -> list[AccessRule]:
    with session_scope() as db:
        return list(db.scalars(select(AccessRule).order_by(AccessRule.id.desc())))


_AUDIT_CATEGORY_PREFIXES = {
    "access": ("access.", "ingest."),
    "settings": ("settings.",),
    "message": ("message.",),
    "storage": ("storage.", "trash."),
    "security": ("security.",),
    "backup": ("backup.",),
}


def _audit_conditions(
    q: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    category: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list:
    conditions = []
    if action:
        conditions.append(AuditLog.action == action)
    prefixes = _AUDIT_CATEGORY_PREFIXES.get(category or "")
    if prefixes:
        conditions.append(or_(*(AuditLog.action.startswith(prefix) for prefix in prefixes)))
    if since:
        conditions.append(AuditLog.created_at >= since)
    if until:
        conditions.append(AuditLog.created_at <= f"{until}T23:59:59.999Z")
    if actor:
        conditions.append(AuditLog.actor == actor)
    term = (q or "").strip()
    if term:
        pattern = f"%{term}%"
        conditions.append(or_(
            AuditLog.action.ilike(pattern),
            AuditLog.actor.ilike(pattern),
            AuditLog.target.ilike(pattern),
            AuditLog.detail.ilike(pattern),
        ))
    return conditions


def list_audit_page(
    limit: int = 200, *, offset: int = 0, q: str | None = None,
    action: str | None = None, actor: str | None = None,
    category: str | None = None, since: str | None = None, until: str | None = None,
) -> tuple[list[AuditLog], int]:
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    conditions = _audit_conditions(
        q=q, action=action, actor=actor, category=category, since=since, until=until
    )
    with session_scope() as db:
        count_stmt = select(func.count()).select_from(AuditLog)
        page_stmt = select(AuditLog)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            page_stmt = page_stmt.where(*conditions)
        total = int(db.scalar(count_stmt) or 0)
        rows = db.scalars(
            page_stmt.order_by(AuditLog.id.desc()).offset(offset).limit(limit)
        )
        return list(rows), total


def list_audit(
    limit: int = 200, *, offset: int = 0, q: str | None = None,
    action: str | None = None, actor: str | None = None,
    category: str | None = None, since: str | None = None, until: str | None = None,
) -> list[AuditLog]:
    items, _total = list_audit_page(
        limit,
        offset=offset,
        q=q,
        action=action,
        actor=actor,
        category=category,
        since=since,
        until=until,
    )
    return items
