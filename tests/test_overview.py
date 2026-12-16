"""概览聚合 API：空库、统计、时区边界、访问/任务/备份/Bot 与降级。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import repository
from vaultpup.db.models import Job, Message, PendingRequest
from vaultpup.db.session import session_scope
from vaultpup.dto import MediaRef, MessageData
from vaultpup.settings.service import get_settings_service
from vaultpup.web import overview
from vaultpup.web.auth import require_user
from vaultpup.web.system_routes import router


class FakeManager:
    def __init__(self, *, running: bool = False, mode: str = "stopped", fallback: bool = False):
        self.running = running
        self.mode_name = mode
        self.fallback = fallback

    def is_running(self) -> bool:
        return self.running

    def mode(self) -> str:
        return self.mode_name

    def is_official_fallback(self) -> bool:
        return self.fallback


@pytest.fixture(autouse=True)
def fake_manager(monkeypatch):
    manager = FakeManager()
    monkeypatch.setattr(overview, "get_manager", lambda: manager)
    return manager


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _seed(
    *,
    chat_id: int,
    message_id: int,
    title: str,
    date: datetime,
    media_sizes: tuple[int, ...] = (),
    text: str | None = "hello",
    caption: str | None = None,
    sender_name: str | None = None,
    content_type: str = "text",
    deleted: bool = False,
) -> int:
    account = repository.ensure_account("bot", 0)
    media = [
        MediaRef(
            kind="photo",
            file_unique_id=f"{chat_id}:{message_id}:{index}",
            size=size,
        )
        for index, size in enumerate(media_sizes)
    ]
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=chat_id,
            tg_message_id=message_id,
            content_type=content_type,
            text=text,
            caption=caption,
            sender_name=sender_name,
            date=date,
            media=media,
            is_deleted=deleted,
            chat_type="channel",
            chat_title=title,
        )
    )


def _mark_deleted(message_id: int) -> None:
    with session_scope() as db:
        row = db.get(Message, message_id)
        assert row is not None
        row.is_deleted = True


def test_overview_empty_database_shape(client: TestClient):
    response = client.get("/api/overview")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "generated_at",
        "totals",
        "today",
        "storage",
        "access",
        "jobs",
        "bot",
        "backup",
        "recent_messages",
        "top_sources",
    }
    assert datetime.fromisoformat(body["generated_at"]).tzinfo is not None
    assert body["totals"] == {"messages": 0, "media": 0, "sources": 0}
    assert body["today"] == {"messages": 0, "media": 0}
    assert body["storage"] == {
        "db_bytes": body["storage"]["db_bytes"],
        "media_bytes": 0,
        "media_files": 0,
        "backups_bytes": 0,
        "backups_count": 0,
        "disk_total": body["storage"]["disk_total"],
        "disk_free": body["storage"]["disk_free"],
    }
    assert body["access"] == {"pending": 0, "mode": "personal"}
    assert body["jobs"] == {"pending": 0, "running": 0, "done": 0, "failed": 0, "total": 0}
    assert body["bot"] == {
        "configured": False,
        "running": False,
        "mode": "stopped",
        "download_limit_mb": None,
    }
    assert body["backup"] == {
        "last_success_at": None,
        "last_error": None,
        "count": 0,
        "bytes": 0,
    }
    assert body["recent_messages"] == []
    assert body["top_sources"] == []


def test_overview_aggregates_and_excludes_deleted(client: TestClient):
    now = datetime.now(timezone.utc)
    first = _seed(
        chat_id=-1001,
        message_id=1,
        title="Alpha",
        date=now - timedelta(minutes=3),
        media_sizes=(100, 200),
        text=None,
        caption="cap",
        sender_name="Alice",
        content_type="photo",
    )
    second = _seed(
        chat_id=-1001,
        message_id=2,
        title="Alpha",
        date=now - timedelta(minutes=1),
        media_sizes=(50,),
        sender_name="Bob",
    )
    third = _seed(
        chat_id=-1002,
        message_id=3,
        title="Beta",
        date=now - timedelta(minutes=2),
        media_sizes=(999,),
    )
    removed = _seed(
        chat_id=-1002,
        message_id=4,
        title="Beta",
        date=now,
        media_sizes=(1000, 1000),
    )
    _mark_deleted(removed)

    body = client.get("/api/overview").json()

    assert body["totals"] == {"messages": 3, "media": 4, "sources": 2}
    ids = [item["id"] for item in body["recent_messages"]]
    assert ids == [second, third, first]
    assert all(set(item) == {
        "id", "tg_chat_id", "content_type", "text", "caption", "date", "sender_name"
    } for item in body["recent_messages"])
    assert body["recent_messages"][1]["caption"] is None
    assert body["recent_messages"][2]["caption"] == "cap"

    sources = body["top_sources"]
    assert [item["tg_chat_id"] for item in sources] == [-1001, -1002]
    assert sources[0] == {
        "tg_chat_id": -1001,
        "title": "Alpha",
        "message_count": 2,
        "media_count": 3,
        "media_bytes": 350,
        "last_date": sources[0]["last_date"],
    }
    assert sources[0]["last_date"] is not None
    assert sources[1]["message_count"] == 1
    assert sources[1]["media_count"] == 1
    assert sources[1]["media_bytes"] == 999


def test_overview_today_uses_configured_timezone():
    get_settings_service().set_plain("timezone", "Asia/Tokyo")
    moment = datetime(2026, 3, 10, 3, 0, tzinfo=timezone.utc)

    _seed(chat_id=-1, message_id=1, title="A", date=datetime(2026, 3, 9, 14, 59, tzinfo=timezone.utc), media_sizes=(1,))
    _seed(chat_id=-1, message_id=2, title="A", date=datetime(2026, 3, 9, 15, 0, tzinfo=timezone.utc), media_sizes=(2, 3))
    _seed(chat_id=-1, message_id=3, title="A", date=datetime(2026, 3, 10, 14, 59, tzinfo=timezone.utc), media_sizes=(4,))
    _seed(chat_id=-1, message_id=4, title="A", date=datetime(2026, 3, 10, 15, 0, tzinfo=timezone.utc), media_sizes=(5,))

    body = overview.build_overview(now=moment)

    assert body["generated_at"] == moment.isoformat()
    assert body["totals"] == {"messages": 4, "media": 5, "sources": 1}
    assert body["today"] == {"messages": 2, "media": 3}


def test_overview_access_jobs_backup_and_bot(client: TestClient, fake_manager, tmp_path):
    svc = get_settings_service()
    svc.set_secret("bot_token", "token")
    fake_manager.running = True
    fake_manager.mode_name = "official_fallback"
    fake_manager.fallback = True

    with session_scope() as db:
        db.add(PendingRequest(kind="user", tg_id=10, status="pending"))
        db.add(PendingRequest(kind="chat", tg_id=-20, status="pending"))
        db.add(PendingRequest(kind="user", tg_id=30, status="approved"))
        for status in ("pending", "running", "done", "done", "failed"):
            db.add(Job(type="download", payload_json={}, status=status))

    backups = svc._app.data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    (backups / "vaultpup-a.tar.gz").write_bytes(b"a" * 10)
    (backups / "vaultpup-b.tar.gz.enc").write_bytes(b"b" * 20)
    svc.set_state("last_backup_at", "2026-01-01T00:00:00+00:00")
    svc.set_state("last_backup_error", "disk full")

    body = client.get("/api/overview").json()

    assert body["access"] == {"pending": 2, "mode": "personal"}
    assert body["jobs"] == {"pending": 1, "running": 1, "done": 2, "failed": 1, "total": 5}
    assert body["backup"] == {
        "last_success_at": "2026-01-01T00:00:00+00:00",
        "last_error": "disk full",
        "count": 2,
        "bytes": 30,
    }
    assert body["storage"]["backups_count"] == 2
    assert body["storage"]["backups_bytes"] == 30
    assert body["bot"] == {
        "configured": True,
        "running": True,
        "mode": "official_fallback",
        "download_limit_mb": 20,
    }


def test_overview_block_failures_degrade_without_500(client: TestClient, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    svc = get_settings_service()
    monkeypatch.setattr(overview, "session_scope", boom)
    monkeypatch.setattr(overview, "get_manager", boom)
    monkeypatch.setattr(overview.job_queue, "stats", boom)
    monkeypatch.setattr(svc, "get_state", boom)

    response = client.get("/api/overview")

    assert response.status_code == 200
    body = response.json()
    assert body["totals"] == {"messages": 0, "media": 0, "sources": 0}
    assert body["today"] == {"messages": 0, "media": 0}
    assert body["recent_messages"] == []
    assert body["top_sources"] == []
    assert body["access"] == {"pending": 0, "mode": "personal"}
    assert body["jobs"] == {"pending": 0, "running": 0, "done": 0, "failed": 0, "total": 0}
    assert body["bot"] == {
        "configured": False,
        "running": False,
        "mode": "stopped",
        "download_limit_mb": None,
    }
    assert body["backup"] == {
        "last_success_at": None,
        "last_error": None,
        "count": 0,
        "bytes": 0,
    }
