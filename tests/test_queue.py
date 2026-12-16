"""jobs 队列：去重、领取、完成、失败退避、重试、租约回收。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from vaultpup.db.models import Job
from vaultpup.db.session import session_scope
from vaultpup.sync import queue


def _naive(value):
    if value is not None and value.tzinfo is not None:
        return value.replace(tzinfo=None)
    return value


def test_enqueue_dedup_and_claim():
    first = queue.enqueue("download", {"x": 1}, dedup_key="d1")
    again = queue.enqueue("download", {"x": 2}, dedup_key="d1")
    assert first == again

    jobs = queue.claim(limit=5)
    assert len(jobs) == 1
    assert jobs[0].id == first
    assert jobs[0].status == "running"
    assert jobs[0].attempts == 1
    assert jobs[0].started_at is not None
    started = jobs[0].started_at

    queue.finish(first)
    done = queue.list_jobs()[0]
    assert done.status == "done"
    assert _naive(done.started_at) == _naive(started)


def test_fail_marks_failed_after_max_attempts():
    job_id = queue.enqueue("download", {}, max_attempts=1)
    assert len(queue.claim()) == 1
    queue.fail(job_id, "boom")
    job = queue.list_jobs()[0]
    assert job.status == "failed"
    assert job.last_error == "boom"


def test_retry_resets_job():
    job_id = queue.enqueue("download", {}, max_attempts=1)
    claimed = queue.claim()
    assert len(claimed) == 1
    assert claimed[0].started_at is not None
    queue.fail(job_id, "boom")
    with session_scope() as db:
        failed_job = db.get(Job, job_id)
        assert failed_job is not None
        assert failed_job.started_at is not None
    assert queue.retry(job_id) is True
    job = queue.list_jobs()[0]
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.last_error is None
    assert job.started_at is None


def test_fail_honors_retry_after():
    job_id = queue.enqueue("download", {})
    assert len(queue.claim()) == 1
    before = datetime.now(timezone.utc)
    queue.fail(job_id, "429", retry_after=42)
    job = queue.list_jobs()[0]
    assert job.status == "pending"
    run_at = job.next_run_at
    if run_at.tzinfo is None:
        run_at = run_at.replace(tzinfo=timezone.utc)
    assert run_at >= before + timedelta(seconds=40)


def test_reap_stale_running_jobs():
    job_id = queue.enqueue("download", {})
    assert len(queue.claim()) == 1
    with session_scope() as db:
        row = db.get(Job, job_id)
        row.locked_until = datetime.now(timezone.utc) - timedelta(seconds=5)

    assert queue.reap_stale() == 1
    job = queue.list_jobs()[0]
    assert job.status == "pending"
    assert job.started_at is None


def _set_job(job_id: int, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.status = status
        job.last_error = error


def test_list_jobs_page_filters_and_paginates():
    first = queue.enqueue("download", {})
    second = queue.enqueue("download", {})
    other = queue.enqueue("transcode", {})
    _set_job(first, "failed")
    _set_job(second, "failed")
    _set_job(other, "done")

    rows, total = queue.list_jobs_page(
        status="failed", job_type="download", limit=1, offset=0
    )
    assert total == 2
    assert [job.id for job in rows] == [second]

    rows, total = queue.list_jobs_page(
        status="failed", job_type="download", limit=1, offset=1
    )
    assert total == 2
    assert [job.id for job in rows] == [first]

    rows, total = queue.list_jobs_page(job_type="transcode")
    assert total == 1
    assert [job.id for job in rows] == [other]


def test_retry_failed_batch_only_failed():
    failed = queue.enqueue("download", {})
    kept = queue.enqueue("transcode", {})
    _set_job(failed, "failed", "boom")
    _set_job(kept, "done")
    started = datetime.now(timezone.utc)
    with session_scope() as db:
        db.get(Job, failed).started_at = started
        db.get(Job, kept).started_at = started

    changed, skipped = queue.retry_failed([failed, kept, 99999])
    assert changed == 1
    assert skipped == [kept, 99999]

    with session_scope() as db:
        job = db.get(Job, failed)
        assert job is not None
        assert job.status == "pending"
        assert job.attempts == 0
        assert job.last_error is None
        assert job.started_at is None
        assert db.get(Job, kept).status == "done"
        assert _naive(db.get(Job, kept).started_at) == _naive(started)


def test_retry_failed_by_status_retries_all_failed():
    first = queue.enqueue("download", {})
    second = queue.enqueue("avatar", {})
    _set_job(first, "failed", "a")
    _set_job(second, "failed", "b")

    changed, skipped = queue.retry_failed(status="failed")

    assert changed == 2
    assert skipped == []
    assert all(job.status == "pending" for job in queue.list_jobs())


def test_stats_detailed_counts_and_average_duration():
    done_id = queue.enqueue("download", {})
    failed_id = queue.enqueue("download", {})
    _set_job(done_id, "done")
    _set_job(failed_id, "failed")
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        job = db.get(Job, done_id)
        assert job is not None
        job.created_at = now - timedelta(seconds=600)
        job.started_at = now - timedelta(milliseconds=1500)
        job.updated_at = now

    data = queue.stats_detailed()

    assert data["by_status"]["done"] == 1
    assert data["by_status"]["failed"] == 1
    assert data["by_type"]["download"]["count"] == 2
    assert data["by_type"]["download"]["by_status"]["failed"] == 1
    assert data["by_type"]["download"]["avg_duration_ms"] == 1500
    assert data["total"] == 2


def test_requeue_resets_started_at():
    job_id = queue.enqueue("download", {"n": 1}, dedup_key="requeue-start")
    claimed = queue.claim()
    assert len(claimed) == 1
    assert claimed[0].started_at is not None
    queue.finish(job_id)

    again, state = queue.requeue("download", {"n": 2}, dedup_key="requeue-start")

    assert again == job_id
    assert state == "requeued"
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        assert job.status == "pending"
        assert job.started_at is None


def test_fail_preserves_started_at_until_next_claim():
    job_id = queue.enqueue("download", {}, max_attempts=2)
    claimed = queue.claim()
    started = claimed[0].started_at
    assert started is not None

    queue.fail(job_id, "boom", retry_after=0)

    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        assert job.status == "pending"
        assert _naive(job.started_at) == _naive(started)


def test_list_jobs_page_failed_first():
    first = queue.enqueue("download", {})
    failed = queue.enqueue("download", {})
    last = queue.enqueue("transcode", {})
    _set_job(first, "done")
    _set_job(failed, "failed")
    _set_job(last, "running")

    rows, total = queue.list_jobs_page(limit=10, failed_first=True)

    assert total == 3
    assert rows[0].id == failed


def test_stats_detailed_ignores_waiting_and_missing_started_at():
    done_id = queue.enqueue("download", {})
    old_id = queue.enqueue("download", {})
    _set_job(done_id, "done")
    _set_job(old_id, "done")
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        job = db.get(Job, done_id)
        assert job is not None
        job.created_at = now - timedelta(minutes=30)
        job.started_at = now - timedelta(milliseconds=800)
        job.updated_at = now
        old_job = db.get(Job, old_id)
        assert old_job is not None
        old_job.created_at = now - timedelta(minutes=30)
        old_job.started_at = None
        old_job.updated_at = now

    data = queue.stats_detailed()

    assert data["by_type"]["download"]["avg_duration_ms"] == 800


def test_media_priority_orders_images_before_video_and_large_files():
    assert queue.media_priority("photo", 1024) < queue.media_priority("video", 1024)
    assert queue.media_priority("photo", 1024) < queue.media_priority("document", 1024)
    small = queue.media_priority("video", 1024)
    large = queue.media_priority("video", 200 * 1024 * 1024)
    assert large > small
    assert queue.media_priority("unknown", 0) == 100


def test_queue_positions_follow_priority_then_id():
    low = queue.enqueue("download", {}, priority=50)
    high = queue.enqueue("download", {}, priority=10)
    same_low = queue.enqueue("download", {}, priority=50)

    positions = queue.queue_positions()
    assert positions[high] == 1
    assert positions[low] == 2
    assert positions[same_low] == 3
    assert queue.queue_position(high) == 1
    assert queue.queue_position(same_low) == 3

    queue.claim(limit=1)
    assert queue.queue_position(high) is None


def test_stats_detailed_reports_percentiles():
    for _ in range(3):
        job_id = queue.enqueue("download", {})
        queue.claim(limit=1)
        queue.finish(job_id)

    stats = queue.stats_detailed()
    entry = stats["by_type"]["download"]
    assert entry["avg_duration_ms"] is not None
    assert entry["p50_duration_ms"] is not None
    assert entry["p95_duration_ms"] is not None
    assert entry["p95_duration_ms"] >= entry["p50_duration_ms"]
    assert stats["p50_duration_ms"] is not None


def test_source_key_from_download_payload():
    from vaultpup.sync.worker import _source_key

    assert _source_key({"chat_id": -100123}) == "source:-100123"
    assert _source_key({"chat_id": 7}) == "source:7"
    assert _source_key({"media_id": 1}) is None
    assert _source_key(None) is None


def test_source_download_concurrency_setting_roundtrip():
    from vaultpup.settings.service import get_settings_service

    svc = get_settings_service()
    assert svc.masked_settings()["source_download_concurrency"] == 2
    result = svc.import_plain({"source_download_concurrency": 3})
    assert "source_download_concurrency" in result["applied"]
    assert svc.masked_settings()["source_download_concurrency"] == 3


def test_fail_permanent_marks_failed_without_retry():
    job_id = queue.enqueue("download", {}, max_attempts=5)
    queue.claim(limit=1)
    queue.fail(job_id, "文件过大", retryable=False)
    job = queue.list_jobs()[0]
    assert job.status == "failed"
    assert job.last_error == "文件过大"


def test_stop_pending_and_running_jobs():
    pending_id = queue.enqueue("download", {})
    running_id = queue.enqueue("download", {})
    queue.claim(limit=2)
    # 已经被 claim 的两个都是 running，先停一个
    assert queue.stop(running_id) == "cancelled"
    assert queue.finish(running_id) is None
    assert queue.list_jobs()[0].status in ("running", "cancelled")
    # 新建一个 pending 再停止
    pending_id = queue.enqueue("transcode", {})
    assert queue.stop(pending_id) == "cancelled"
    assert queue.retry(pending_id) is True
    assert queue.list_jobs(status="pending")


def test_retry_rejects_running_job():
    job_id = queue.enqueue("download", {})
    queue.claim(limit=1)
    assert queue.retry(job_id) is False


def test_cleanup_jobs_removes_old_done_and_cancelled():
    from sqlalchemy import update

    old = datetime.now(timezone.utc) - timedelta(days=40)
    done_id = queue.enqueue("download", {})
    cancelled_id = queue.enqueue("download", {})
    with session_scope() as db:
        db.execute(
            update(Job).where(Job.id == done_id).values(status="done", updated_at=old)
        )
        db.execute(
            update(Job).where(Job.id == cancelled_id).values(
                status="cancelled", updated_at=old
            )
        )
    assert queue.cleanup_jobs(30) == 2
    assert queue.cleanup_jobs(0) == 0


def test_enqueue_requeues_failed_job_with_same_key():
    job_id = queue.enqueue("download", {"n": 1}, max_attempts=1, dedup_key="retry-failed")
    assert len(queue.claim()) == 1
    queue.fail(job_id, "boom")
    assert queue.list_jobs()[0].status == "failed"

    again = queue.enqueue("download", {"n": 2}, dedup_key="retry-failed")

    assert again == job_id
    job = queue.list_jobs()[0]
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.last_error is None
    assert job.payload_json == {"n": 2}


def test_extend_lease_and_release():
    job_id = queue.enqueue("download", {})
    claimed = queue.claim()
    assert len(claimed) == 1
    assert queue.extend_lease(job_id, seconds=120) is True

    queue.release(job_id)

    job = queue.list_jobs()[0]
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.locked_by is None
    assert job.locked_until is None
    assert job.started_at is None


def test_enqueue_requeues_cancelled_job_with_same_key():
    job_id = queue.enqueue("download", {"n": 1}, dedup_key="retry-cancelled")
    assert queue.stop(job_id) == "cancelled"
    again = queue.enqueue("download", {"n": 2}, dedup_key="retry-cancelled")
    assert again == job_id
    job = queue.list_jobs()[0]
    assert job.status == "pending"
    assert job.attempts == 0
    assert job.payload_json == {"n": 2}
