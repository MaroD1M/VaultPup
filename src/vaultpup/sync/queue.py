"""基于 jobs 表的轻量队列（无外部依赖）。

- `dedup_key` 去重：同一 key 在 pending/running/done 时不再入队。
- `locked_until` 可见性超时：worker 领取后持有租约，崩溃后由 `reap_stale` 回收。
- 退避重试：失败按 BACKOFF 指数退避，超过 max_attempts 标记 failed。
"""

from __future__ import annotations

import math
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete, func, select, update

from vaultpup.db.models import Job
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

BACKOFF = [60, 300, 1800, 7200, 21600]  # 秒
LOCK_TIMEOUT = 300
WORKER_ID = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"


def enqueue(
    job_type: str,
    payload: dict,
    *,
    max_attempts: int = 5,
    dedup_key: str | None = None,
    priority: int = 100,
) -> int:
    with session_scope() as db:
        if dedup_key:
            existing = db.scalar(
                select(Job).where(Job.dedup_key == dedup_key)
            )
            if existing is not None:
                if existing.status in ("failed", "cancelled"):
                    existing.type = job_type
                    existing.payload_json = payload
                    existing.status = "pending"
                    existing.attempts = 0
                    existing.max_attempts = max(1, int(max_attempts))
                    existing.last_error = None
                    existing.locked_by = None
                    existing.locked_until = None
                    existing.started_at = None
                    existing.priority = priority
                    existing.next_run_at = datetime.now(timezone.utc)
                return existing.id
        job = Job(
            type=job_type,
            payload_json=payload,
            max_attempts=max_attempts,
            dedup_key=dedup_key,
            priority=priority,
        )
        db.add(job)
        db.flush()
        return job.id


ACTIVE_STATUSES = ("pending", "running")

# 媒体优先级：数值越小越先执行；图片/贴纸优先，视频/大文件后置。
_MEDIA_PRIORITY = {
    "photo": 10,
    "sticker": 15,
    "animation": 30,
    "video": 40,
    "video_note": 40,
    "voice": 50,
    "audio": 50,
    "document": 60,
}
_LARGE_MEDIA_BYTES = 100 * 1024 * 1024


def media_priority(kind: str, size_bytes: int | None = 0) -> int:
    base = _MEDIA_PRIORITY.get(kind, 100)
    if int(size_bytes or 0) >= _LARGE_MEDIA_BYTES:
        base += 30
    return base


def queue_positions() -> dict[int, int]:
    """返回所有 pending 任务按 (priority, id) 排序后的队列位置（从 1 开始）。"""
    with session_scope() as db:
        ids = db.scalars(
            select(Job.id)
            .where(Job.status == "pending")
            .order_by(Job.priority, Job.id)
        )
        return {job_id: index for index, job_id in enumerate(ids, start=1)}


def queue_position(job_id: int) -> int | None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "pending":
            return None
        count = db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.status == "pending",
                (Job.priority < job.priority)
                | ((Job.priority == job.priority) & (Job.id <= job.id)),
            )
        )
        return int(count or 0) or None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_job(job_id: int) -> Job | None:
    with session_scope() as db:
        return db.get(Job, job_id)


def latest_for_key(dedup_key: str) -> Job | None:
    with session_scope() as db:
        return db.scalar(
            select(Job)
            .where(Job.dedup_key == dedup_key)
            .order_by(Job.id.desc())
            .limit(1)
        )


def requeue(
    job_type: str,
    payload: dict,
    *,
    max_attempts: int = 5,
    dedup_key: str | None = None,
    priority: int = 100,
) -> tuple[int, str]:
    """安全重新入队：复用同 key 的任务，但绝不覆盖 pending/running 任务。

    返回 ``(job_id, state)``，state 为 ``active``/``requeued``/``created``。
    """
    with session_scope() as db:
        existing = None
        if dedup_key:
            existing = db.scalar(
                select(Job)
                .where(Job.dedup_key == dedup_key)
                .order_by(Job.id.desc())
                .limit(1)
            )
        if existing is not None:
            if existing.status in ACTIVE_STATUSES:
                return existing.id, "active"
            existing.type = job_type
            existing.payload_json = payload
            existing.status = "pending"
            existing.attempts = 0
            existing.max_attempts = max(1, int(max_attempts))
            existing.last_error = None
            existing.locked_by = None
            existing.locked_until = None
            existing.started_at = None
            existing.priority = priority
            existing.next_run_at = datetime.now(timezone.utc)
            return existing.id, "requeued"
        job = Job(
            type=job_type,
            payload_json=payload,
            max_attempts=max_attempts,
            dedup_key=dedup_key,
            priority=priority,
        )
        db.add(job)
        db.flush()
        return job.id, "created"


def reconcile_stuck_media(
    *,
    now: datetime | None = None,
    older_than: float = 900.0,
    cooldown: float = 900.0,
    limit: int = 20,
) -> int:
    """回收长时间未终态且没有活跃任务的媒体。

    通过任务 ``updated_at`` 冷却避免每次轮询都重复入队，防止重试风暴。
    """
    from vaultpup.db import repository

    current = _as_utc(now) or datetime.now(timezone.utc)
    cutoff = current - timedelta(seconds=max(0.0, float(older_than)))
    cooldown_cutoff = current - timedelta(seconds=max(0.0, float(cooldown)))
    requeued = 0
    for media in repository.list_stuck_media(cutoff, limit=limit):
        if not media.telegram_file_id:
            repository.mark_media_failed(media.id, "缺少 Telegram 文件标识，无法重新下载")
            continue
        key = f"download:{media.id}"
        job = latest_for_key(key)
        if job is not None:
            if job.status in ACTIVE_STATUSES:
                continue
            if job.status == "cancelled":
                continue
            last_change = _as_utc(job.updated_at) or _as_utc(job.created_at)
            if last_change is not None and last_change > cooldown_cutoff:
                continue
        message = repository.get_message(media.message_id)
        payload = {
            "media_id": media.id,
            "source": "bot",
            "file_id": media.telegram_file_id,
            "file_unique_id": media.telegram_file_unique_id,
            "kind": media.kind,
            "sticker_format": media.sticker_format,
            "chat_id": getattr(message, "tg_chat_id", None),
            "message_id": media.message_id,
        }
        _job_id, state = requeue(
            "download",
            payload,
            dedup_key=key,
            priority=media_priority(media.kind, media.size_bytes),
        )
        if state == "active":
            continue
        repository.reset_media_for_retry(media.id)
        requeued += 1
    return requeued


def reap_stale() -> int:
    """回收租约过期的 running 任务（worker 崩溃）。"""
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        result = db.execute(
            update(Job)
            .where(Job.status == "running", Job.locked_until < now)
            .values(
                status="pending",
                locked_by=None,
                locked_until=None,
                started_at=None,
            )
        )
        return getattr(result, "rowcount", 0) or 0


def _lease_seconds() -> int:
    timeout = 0
    try:
        from vaultpup.settings.service import get_settings_service

        timeout = get_settings_service().get_int(
            "job_timeout_seconds", 0, minimum=0, maximum=86400
        )
    except Exception:  # noqa: BLE001 - 数据库不可用时使用默认租约
        timeout = 0
    if timeout > 0:
        return max(LOCK_TIMEOUT, timeout + 60)
    return LOCK_TIMEOUT


def claim(limit: int = 5) -> list[Job]:
    """领取一批待执行任务并标记 running（带租约，条件更新避免并发重复领取）。"""
    reap_stale()
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=_lease_seconds())
    with session_scope() as db:
        candidate_ids = list(
            db.scalars(
                select(Job.id)
                .where(Job.status == "pending", Job.next_run_at <= now)
                .order_by(Job.priority, Job.id)
                .limit(max(1, limit) * 2)
            )
        )
        claimed_ids: list[int] = []
        for job_id in candidate_ids:
            if len(claimed_ids) >= limit:
                break
            result = db.execute(
                update(Job)
                .where(
                    Job.id == job_id,
                    Job.status == "pending",
                    Job.next_run_at <= now,
                )
                .values(
                    status="running",
                    attempts=func.coalesce(Job.attempts, 0) + 1,
                    started_at=now,
                    locked_by=WORKER_ID,
                    locked_until=lease_until,
                )
                .execution_options(synchronize_session=False)
            )
            if (getattr(result, "rowcount", 0) or 0) == 1:
                claimed_ids.append(job_id)
        if not claimed_ids:
            return []
        db.expire_all()
        claimed: list[Job] = []
        for job_id in claimed_ids:
            row = db.get(Job, job_id)
            if row is not None:
                claimed.append(row)
        return claimed


def extend_lease(job_id: int, seconds: int | None = None) -> bool:
    now = datetime.now(timezone.utc)
    ttl = seconds if seconds is not None else _lease_seconds()
    with session_scope() as db:
        result = db.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == "running",
                Job.locked_by == WORKER_ID,
            )
            .values(locked_until=now + timedelta(seconds=max(1, ttl)))
            .execution_options(synchronize_session=False)
        )
        return (getattr(result, "rowcount", 0) or 0) > 0


def release(job_id: int) -> None:
    """worker 被取消时释放未完成任务，避免长时间占用 running 租约。"""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status != "running" or job.locked_by != WORKER_ID:
            return
        job.status = "pending"
        job.attempts = max(0, int(job.attempts or 0) - 1)
        job.started_at = None
        job.locked_by = None
        job.locked_until = None


def finish(job_id: int) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        if job.status == "cancelled":
            job.locked_by = None
            job.locked_until = None
            return
        job.status = "done"
        job.last_error = None
        job.locked_by = None
        job.locked_until = None


def fail(
    job_id: int,
    error: str,
    *,
    retry_after: float | None = None,
    retryable: bool = True,
) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        if job.status == "cancelled":
            job.locked_by = None
            job.locked_until = None
            return
        job.last_error = error[:2000]
        job.locked_by = None
        job.locked_until = None
        if not retryable or job.attempts >= job.max_attempts:
            job.status = "failed"
        else:
            job.status = "pending"
            delay = retry_after if retry_after is not None else BACKOFF[
                min(job.attempts - 1, len(BACKOFF) - 1)
            ]
            job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=float(delay))


def stop(job_id: int) -> str | None:
    """停止任务：pending 立即取消；running 仅停止后续流程/重试。"""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status not in ("pending", "running"):
            return None
        previous = job.status
        job.status = "cancelled"
        if previous == "pending":
            job.locked_by = None
            job.locked_until = None
        else:
            # 保留 running 租约，避免旧 worker 收尾期间被立即重新执行。
            job.last_error = "用户停止后续自动重试"
        return "cancelled"


def is_cancelled(job_id: int) -> bool:
    with session_scope() as db:
        job = db.get(Job, job_id)
        return job is not None and job.status == "cancelled"


def retry(job_id: int) -> bool:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.status == "running":
            return False
        now = datetime.now(timezone.utc)
        locked_until = _as_utc(job.locked_until)
        if job.locked_by and locked_until is not None and locked_until > now:
            return False
        job.status = "pending"
        job.attempts = 0
        job.last_error = None
        job.locked_by = None
        job.locked_until = None
        job.started_at = None
        job.next_run_at = datetime.now(timezone.utc)
        return True


JOB_STATUSES = ("pending", "running", "done", "failed", "cancelled")


def _filtered(stmt, status: str | None, job_type: str | None):
    if status:
        stmt = stmt.where(Job.status == status)
    if job_type:
        stmt = stmt.where(Job.type == job_type)
    return stmt


def list_jobs(
    status: str | None = None,
    limit: int = 100,
    *,
    job_type: str | None = None,
    offset: int = 0,
) -> list[Job]:
    with session_scope() as db:
        stmt = (
            _filtered(select(Job), status, job_type)
            .order_by(Job.id.desc())
            .offset(max(0, int(offset)))
            .limit(max(1, int(limit)))
        )
        return list(db.scalars(stmt))


def count_jobs(status: str | None = None, *, job_type: str | None = None) -> int:
    with session_scope() as db:
        stmt = _filtered(select(func.count()).select_from(Job), status, job_type)
        return int(db.scalar(stmt) or 0)


def list_jobs_page(
    status: str | None = None,
    *,
    job_type: str | None = None,
    limit: int = 100,
    offset: int = 0,
    failed_first: bool = False,
) -> tuple[list[Job], int]:
    with session_scope() as db:
        safe_offset = max(0, int(offset))
        safe_limit = max(1, int(limit))
        total = int(
            db.scalar(_filtered(select(func.count()).select_from(Job), status, job_type))
            or 0
        )
        stmt = _filtered(select(Job), status, job_type)
        if failed_first:
            stmt = stmt.order_by(
                case((Job.status == "failed", 0), else_=1),
                Job.id.desc(),
            )
        else:
            stmt = stmt.order_by(Job.id.desc())
        stmt = stmt.offset(safe_offset).limit(safe_limit)
        return list(db.scalars(stmt)), total


def retry_failed(
    ids: list[int] | None = None,
    *,
    status: str | None = None,
) -> tuple[int, list[int]]:
    with session_scope() as db:
        requested = list(dict.fromkeys(ids)) if ids is not None else None
        if requested is not None and not requested:
            return 0, []
        stmt = select(Job).where(Job.status == "failed")
        if status and status != "failed":
            return 0, requested or []
        if requested is not None:
            stmt = stmt.where(Job.id.in_(requested))
        jobs = list(db.scalars(stmt))
        changed_ids: list[int] = []
        for job in jobs:
            job.status = "pending"
            job.attempts = 0
            job.last_error = None
            job.locked_by = None
            job.locked_until = None
            job.started_at = None
            job.next_run_at = datetime.now(timezone.utc)
            changed_ids.append(job.id)
        changed = set(changed_ids)
        skipped = [job_id for job_id in requested or [] if job_id not in changed]
        return len(changed_ids), skipped


def stats() -> dict[str, int]:
    with session_scope() as db:
        rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
        return {status: count for status, count in rows}


def _percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (percent / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[int(rank)]
    return ordered[low] * (high - rank) + ordered[high] * (rank - low)


def _duration_ms(started: datetime | None, updated: datetime | None) -> float | None:
    start = _as_utc(started)
    end = _as_utc(updated)
    if start is None or end is None:
        return None
    value = (end - start).total_seconds() * 1000
    return value if value >= 0 else None


def cleanup_jobs(retention_days: int, *, now: datetime | None = None) -> int:
    """删除超过保留期的 done/cancelled 任务；0 表示手动清理。"""
    if retention_days <= 0:
        return 0
    current = _as_utc(now) or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=int(retention_days))
    with session_scope() as db:
        result = db.execute(
            delete(Job).where(
                Job.status.in_(("done", "cancelled")),
                Job.updated_at < cutoff,
            )
        )
        removed = int(getattr(result, "rowcount", 0) or 0)
    if removed:
        log.info("jobs_cleaned", removed=removed, retention_days=retention_days)
    return removed


def stats_detailed() -> dict:
    with session_scope() as db:
        rows = db.execute(
            select(Job.type, Job.status, func.count()).group_by(Job.type, Job.status)
        ).all()
        done_rows = db.execute(
            select(Job.type, Job.started_at, Job.updated_at).where(
                Job.status.in_(("done", "failed"))
            )
        ).all()
    by_status: dict[str, int] = {status: 0 for status in JOB_STATUSES}
    by_type: dict[str, dict] = {}
    for job_type, status, count in rows:
        count = int(count)
        by_status[status] = by_status.get(status, 0) + count
        entry = by_type.setdefault(
            job_type, {"count": 0, "by_status": {}, "avg_duration_ms": None}
        )
        entry["count"] += count
        entry["by_status"][status] = entry["by_status"].get(status, 0) + count
    durations: dict[str, list[float]] = {}
    for job_type, started, updated in done_rows:
        value = _duration_ms(started, updated)
        if value is not None:
            durations.setdefault(job_type, []).append(value)
    for job_type, entry in by_type.items():
        values = durations.get(job_type)
        if values:
            entry["avg_duration_ms"] = int(round(sum(values) / len(values)))
            p50 = _percentile(values, 50)
            p95 = _percentile(values, 95)
            entry["p50_duration_ms"] = int(round(p50)) if p50 is not None else None
            entry["p95_duration_ms"] = int(round(p95)) if p95 is not None else None
    all_values = [value for values in durations.values() for value in values]
    total = sum(by_status.values())
    result: dict = {"by_status": by_status, "by_type": by_type, "total": total}
    if all_values:
        p50 = _percentile(all_values, 50)
        p95 = _percentile(all_values, 95)
        result["p50_duration_ms"] = int(round(p50)) if p50 is not None else None
        result["p95_duration_ms"] = int(round(p95)) if p95 is not None else None
    result.update(by_status)
    return result
