"""任务面板 API：筛选、分页、批量重试与参数校验。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db.models import Job
from vaultpup.db.session import session_scope
from vaultpup.sync import queue
from vaultpup.web.auth import require_user
from vaultpup.web.routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _job(job_type: str = "download", status: str = "pending") -> int:
    job_id = queue.enqueue(job_type, {})
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.status = status
        if status == "failed":
            job.last_error = "boom"
    return job_id


def test_jobs_api_filters_and_paginates(client: TestClient):
    first = _job("download", "failed")
    second = _job("download", "failed")
    _job("transcode", "done")

    response = client.get(
        "/api/jobs",
        params={"status": "failed", "type": "download", "limit": 1, "offset": 0},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["next_offset"] == 1
    assert [item["id"] for item in body["items"]] == [second]
    assert body["items"][0]["duration_ms"] is None
    assert body["stats"]["by_status"]["failed"] == 2
    assert body["stats"]["by_type"]["download"]["count"] == 2
    assert first != second

    response = client.get(
        "/api/jobs",
        params={"status": "failed", "type": "download", "limit": 1, "offset": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [first]
    assert body["next_offset"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"status": "bogus"},
        {"type": "Bad Type"},
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
    ],
)
def test_jobs_api_rejects_invalid_params(client: TestClient, params: dict):
    response = client.get("/api/jobs", params=params)
    assert response.status_code == 400


def test_jobs_api_stats_include_duration_and_updated_at(client: TestClient):
    job_id = _job("download", "done")
    now = datetime.now(timezone.utc)
    started = now - timedelta(milliseconds=2000)
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.created_at = now - timedelta(minutes=20)
        job.started_at = started
        job.updated_at = now

    response = client.get("/api/jobs")

    assert response.status_code == 200
    body = response.json()
    item = body["items"][0]
    assert item["duration_ms"] == 2000
    assert item["started_at"] is not None
    assert item["updated_at"] is not None
    assert body["stats"]["by_type"]["download"]["avg_duration_ms"] == 2000


def test_jobs_api_duration_null_without_started_at(client: TestClient):
    job_id = _job("download", "done")
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.created_at = now - timedelta(minutes=20)
        job.started_at = None
        job.updated_at = now

    response = client.get("/api/jobs")

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["started_at"] is None
    assert item["duration_ms"] is None


def test_jobs_api_failed_duration_uses_started_at(client: TestClient):
    job_id = _job("download", "failed")
    now = datetime.now(timezone.utc)
    with session_scope() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.created_at = now - timedelta(minutes=20)
        job.started_at = now - timedelta(milliseconds=1200)
        job.updated_at = now

    response = client.get("/api/jobs")

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["duration_ms"] == 1200


def test_jobs_api_failed_first_order(client: TestClient):
    first = _job("download", "done")
    failed = _job("download", "failed")
    last = _job("download", "running")

    response = client.get("/api/jobs", params={"failed_first": "true"})

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert ids[0] == failed
    assert ids[1:] == [last, first]


def test_jobs_batch_retry_only_changes_failed(client: TestClient):
    failed = _job("download", "failed")
    kept = _job("transcode", "done")
    started = datetime.now(timezone.utc)
    with session_scope() as db:
        db.get(Job, failed).started_at = started

    response = client.post("/api/jobs/retry", json={"ids": [failed, kept, 99999]})

    assert response.status_code == 200
    body = response.json()
    assert body["changed"] == 1
    assert body["skipped"] == [kept, 99999]
    with session_scope() as db:
        retried = db.get(Job, failed)
        assert retried is not None
        assert retried.status == "pending"
        assert retried.attempts == 0
        assert retried.last_error is None
        assert retried.started_at is None
        assert db.get(Job, kept).status == "done"


def test_jobs_batch_retry_by_failed_status(client: TestClient):
    first = _job("download", "failed")
    second = _job("avatar", "failed")
    started = datetime.now(timezone.utc)
    with session_scope() as db:
        db.get(Job, first).started_at = started
        db.get(Job, second).started_at = started

    response = client.post("/api/jobs/retry", json={"status": "failed"})

    assert response.status_code == 200
    assert response.json() == {"changed": 2, "skipped": []}
    with session_scope() as db:
        assert db.get(Job, first).status == "pending"
        assert db.get(Job, second).status == "pending"
        assert db.get(Job, first).started_at is None
        assert db.get(Job, second).started_at is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": "done"},
        {"status": "running"},
        {"ids": [0]},
        {"ids": [-1]},
    ],
)
def test_jobs_batch_retry_rejects_invalid_params(client: TestClient, body: dict):
    response = client.post("/api/jobs/retry", json=body)
    assert response.status_code == 400


def test_jobs_single_retry_still_available(client: TestClient):
    job_id = _job("download", "failed")

    response = client.post(f"/api/jobs/{job_id}/retry")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    with session_scope() as db:
        assert db.get(Job, job_id).status == "pending"


def test_jobs_api_exposes_queue_position_for_pending(client: TestClient):
    first = _job("download", "pending")
    second = _job("download", "pending")

    response = client.get("/api/jobs", params={"status": "pending"})
    body = response.json()
    by_id = {item["id"]: item for item in body["items"]}
    assert by_id[first]["queue_position"] == 1
    assert by_id[second]["queue_position"] == 2


def test_media_status_reports_stage_and_queue_position(client: TestClient):
    from vaultpup.db import repository
    from vaultpup.dto import MediaRef, MessageData

    account = repository.ensure_account("bot", 0)
    message_id = repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=1,
            content_type="photo",
            media=[MediaRef(kind="photo", file_id="f1", file_unique_id="u1")],
        )
    )
    media = repository.media_for_message(message_id)[0]
    job_id = queue.enqueue(
        "download",
        {"media_id": media.id},
        dedup_key=f"download:{media.id}",
        priority=queue.media_priority("photo", 0),
    )

    response = client.get(f"/api/media/{media.id}/status")
    body = response.json()
    assert body["status"] == "pending"
    assert body["stage"] == "queued"
    assert body["queue_position"] == 1
    assert body["job_id"] == job_id


def _media_job() -> tuple[int, int]:
    from vaultpup.db import repository
    from vaultpup.dto import MediaRef, MessageData

    account = repository.ensure_account("bot", 0)
    message_id = repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=1,
            content_type="photo",
            media=[MediaRef(kind="photo", file_id="f1", file_unique_id="u1")],
        )
    )
    media = repository.media_for_message(message_id)[0]
    job_id = queue.enqueue(
        "download",
        {"media_id": media.id, "chat_id": 1},
        dedup_key=f"download:{media.id}",
    )
    return media.id, job_id


def test_media_retry_force_and_stop(client: TestClient):
    media_id, job_id = _media_job()

    status = client.get(f"/api/media/{media_id}/status").json()
    assert status["stage"] == "queued"
    assert status["job_status"] == "pending"

    retried = client.post(f"/api/media/{media_id}/retry", params={"force": "true"})
    assert retried.status_code == 200
    assert retried.json()["job_id"] == job_id

    stopped = client.post(f"/api/media/{media_id}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "cancelled"

    status = client.get(f"/api/media/{media_id}/status").json()
    assert status["stage"] == "stopped"
    assert status["status"] == "failed"

    retried = client.post(f"/api/media/{media_id}/retry")
    assert retried.status_code == 200


def test_jobs_stop_endpoint(client: TestClient):
    job_id = _job("download", "pending")
    response = client.post(f"/api/jobs/{job_id}/stop")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    listed = client.get("/api/jobs", params={"status": "cancelled"}).json()
    assert any(item["id"] == job_id for item in listed["items"])
