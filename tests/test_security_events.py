from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.access import pending as pending_mod
from vaultpup.access import security
from vaultpup.db.models import SecurityEvent
from vaultpup.db.session import session_scope
from vaultpup.web.auth import require_user
from vaultpup.web.security_routes import router as security_router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(security_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _event(subject_key: str) -> SecurityEvent:
    with session_scope() as db:
        from sqlalchemy import select

        row = db.scalar(
            select(SecurityEvent).where(SecurityEvent.subject_key == subject_key)
        )
        assert row is not None
        return row


def test_record_aggregates_without_storing_content():
    security.record_observation(
        "user",
        42,
        username="alice",
        display_name="Alice",
        event_type="media",
        content_type="photo",
        media_count=2,
        size_bytes=1024,
        text_length=12,
        content_hash="a" * 64,
    )
    security.record_observation(
        "user",
        42,
        username="alice",
        display_name="Alice",
        event_type="command",
        command_name="find",
        text_length=20,
    )

    row = _event("user:42")
    assert row.count == 2
    assert row.event_types == "media,command"
    assert row.command_name == "find"
    assert row.media_count == 2
    assert row.size_bytes == 1024
    assert row.text_length == 20
    assert row.status == "observed"
    assert "media" in (row.risk_flags or "")
    assert "command" in (row.risk_flags or "")
    # 模型没有正文字段，确保不会意外保存原文。
    assert "text" not in SecurityEvent.__table__.columns
    assert "caption" not in SecurityEvent.__table__.columns


def test_unknown_source_subject_uses_username():
    security.record_observation("user", None, username="@Bob", display_name="Bob")
    row = _event("user:@bob")
    assert row.tg_user_id is None
    assert row.username == "@Bob"


def test_group_event_splits_user_and_chat_ids():
    security.record_observation(
        "group",
        -100123,
        tg_user_id=7,
        tg_chat_id=-100123,
        username="carol",
        display_name="Group",
        event_type="message",
    )
    row = _event("group:-100123")
    assert row.tg_user_id == 7
    assert row.tg_chat_id == -100123


def test_api_list_filters_summary_and_pagination(client: TestClient):
    for index in range(3):
        security.record_observation(
            "user", 100 + index, username=f"u{index}", event_type="message"
        )
    security.record_observation("user", 200, username="cmd", event_type="command", command_name="jobs")

    response = client.get("/api/security/events", params={"limit": 2, "offset": 0})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert len(body["items"]) == 2
    assert body["next_offset"] == 2
    assert body["summary"]["total_sources"] == 4

    filtered = client.get("/api/security/events", params={"event_type": "command"})
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["command_name"] == "jobs"

    searched = client.get("/api/security/events", params={"q": "u1"})
    assert searched.json()["total"] == 1

    summary = client.get("/api/security/summary")
    assert summary.json()["observed_events"] == 4

    bad = client.get("/api/security/events", params={"event_type": "nope"})
    assert bad.status_code == 400


def test_actions_allow_deny_ignore_delete(client: TestClient):
    event_id = security.record_observation(
        "user", 321, username="mallory", display_name="Mallory"
    )
    assert event_id is not None

    assert client.post(f"/api/security/events/{event_id}/ignore").json() == {"ok": True}
    assert _event("user:321").status == "ignored"

    assert client.post(f"/api/security/events/{event_id}/allow").json() == {"ok": True}
    assert _event("user:321").status == "allowlisted"
    rules = pending_mod.list_rules()
    assert any(r.tg_id == 321 and r.action == "allow" for r in rules)

    denied_id = security.record_observation("user", 654, username="eve")
    assert client.post(f"/api/security/events/{denied_id}/deny").json() == {"ok": True}
    assert _event("user:654").status == "denied"
    assert any(r.tg_id == 654 and r.action == "deny" for r in pending_mod.list_rules())

    assert client.delete(f"/api/security/events/{event_id}").json() == {"ok": True}
    assert security.get_event(event_id) is None
    assert client.delete(f"/api/security/events/{event_id}").status_code == 404


def test_clear_and_csv_export(client: TestClient):
    security.record_observation("user", 1, username="a=cmd", display_name="=A")
    security.record_observation("user", 2, username="b", event_type="media", media_count=1)

    exported = client.get("/api/security/events/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    text = exported.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0][0] == "first_seen"
    assert any(row[6] == "'=A" for row in rows[1:])

    cleared = client.post("/api/security/events/clear", params={"status": "observed"})
    assert cleared.json()["removed"] == 2


def test_cleanup_respects_retention():
    security.record_observation("user", 1, username="old")
    old = datetime.now(timezone.utc) - timedelta(days=40)
    with session_scope() as db:
        row = db.get(SecurityEvent, 1)
        assert row is not None
        row.last_seen = old

    assert security.cleanup(0) == 0
    assert security.cleanup(30) == 1
    assert security.get_event(1) is None


def test_security_retention_setting_roundtrip(client: TestClient):
    from vaultpup.settings.service import get_settings_service

    svc = get_settings_service()
    assert svc.get_security_retention_days() == 30
    svc.set_security_retention_days(7)
    assert svc.get_security_retention_days() == 7
    with pytest.raises(ValueError):
        svc.set_security_retention_days(-1)


async def _answer(*_args, **_kwargs):
    return None


def test_denied_message_is_observed_but_not_archived():
    import asyncio
    from types import SimpleNamespace

    from sqlalchemy import func, select

    from vaultpup.db.models import Message
    from vaultpup.ingest import bot_ingest
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("personal")
    message = SimpleNamespace(
        chat=SimpleNamespace(id=7, type="private", username=None, title=None),
        from_user=SimpleNamespace(id=7, full_name="Mallory", username="mallory"),
        message_id=1,
        text="super secret body",
        caption=None,
        photo=None,
        answer=_answer,
    )

    result = asyncio.run(bot_ingest.process_message(message))
    assert result["decision"] == "deny"

    row = _event("user:7")
    assert row.text_length == len("super secret body")
    assert row.content_hash
    assert row.display_name == "Mallory"
    with session_scope() as db:
        assert int(db.scalar(select(func.count()).select_from(Message)) or 0) == 0


def test_non_admin_command_records_only_command_name():
    import asyncio
    from types import SimpleNamespace

    from vaultpup.ingest import bot_ingest
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("personal")
    message = SimpleNamespace(
        chat=SimpleNamespace(id=8, type="private", username=None, title=None),
        from_user=SimpleNamespace(id=8, full_name="Eve", username="eve"),
        message_id=2,
        text="/find secret query",
        caption=None,
        answer=_answer,
    )

    asyncio.run(bot_ingest._handle_command(message))
    row = _event("user:8")
    assert row.event_type == "command"
    assert row.command_name == "find"
    assert row.text_length == len("/find secret query")
