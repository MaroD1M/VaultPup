"""提醒：repo CRUD/校验、到期选择、发送循环与 API 形状。"""

from __future__ import annotations

import asyncio
import itertools
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import reminders, repository
from vaultpup.dto import MessageData
from vaultpup.runtime import reminder_tick
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.reminder_routes import router

_counter = itertools.count(1)


def _message(text: str = "hello") -> int:
    account_id = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=1,
            tg_message_id=next(_counter),
            content_type="text",
            text=text,
        )
    )


def _future(seconds: int = 300) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_create_list_delete_and_validation():
    message_id = _message("提醒内容")
    when = _future()
    created = reminders.create_reminder(message_id, when.isoformat())

    assert created["message_id"] == message_id
    assert created["sent_at"] is None
    assert created["remind_at"] is not None
    assert created["message"]["id"] == message_id
    assert created["message"]["text"] == "提醒内容"

    items = reminders.list_reminders("pending")
    assert [item["id"] for item in items] == [created["id"]]

    assert reminders.delete_reminder(created["id"]) is True
    assert reminders.list_reminders("pending") == []

    with pytest.raises(LookupError):
        reminders.create_reminder(99999, when.isoformat())
    with pytest.raises(ValueError):
        reminders.create_reminder(message_id, (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat())
    with pytest.raises(ValueError):
        reminders.create_reminder(message_id, "not-a-date")
    with pytest.raises(LookupError):
        reminders.delete_reminder(99999)


def test_due_selection_and_mark_sent():
    message_id = _message()
    when = _future(60)
    created = reminders.create_reminder(message_id, when.isoformat())

    assert reminders.due_reminders(now=_future(10)) == []
    due = reminders.due_reminders(now=when + timedelta(seconds=1))
    assert [item["id"] for item in due] == [created["id"]]

    assert reminders.mark_sent(created["id"]) is True
    assert reminders.due_reminders(now=when + timedelta(seconds=1)) == []
    sent = reminders.list_reminders("sent")
    assert [item["id"] for item in sent] == [created["id"]]
    assert sent[0]["sent_at"] is not None


def test_reminder_loop_marks_sent_on_success():
    message_id = _message("循环成功")
    created = reminders.create_reminder(message_id, _future(30).isoformat())
    get_settings_service().set_admin_tg_id(12345)
    calls: list[tuple[int, str]] = []

    async def sender(chat_id: int, text: str) -> None:
        calls.append((chat_id, text))

    sent = asyncio.run(
        reminder_tick(sender=sender, now=_future(120))
    )

    assert sent == 1
    assert calls and calls[0][0] == 12345
    assert f"#{message_id}" in calls[0][1]
    assert "循环成功" in calls[0][1]
    assert reminders.list_reminders("pending") == []
    assert reminders.list_reminders("sent")[0]["id"] == created["id"]


def test_reminder_loop_keeps_pending_on_failure():
    message_id = _message("循环失败")
    created = reminders.create_reminder(message_id, _future(30).isoformat())
    get_settings_service().set_admin_tg_id(12345)

    async def sender(_chat_id: int, _text: str) -> None:
        raise RuntimeError("network down")

    sent = asyncio.run(reminder_tick(sender=sender, now=_future(120)))

    assert sent == 0
    pending = reminders.list_reminders("pending")
    assert [item["id"] for item in pending] == [created["id"]]
    assert pending[0]["sent_at"] is None


def test_reminder_loop_skips_without_admin():
    message_id = _message()
    reminders.create_reminder(message_id, _future(30).isoformat())
    calls: list[tuple[int, str]] = []

    async def sender(chat_id: int, text: str) -> None:
        calls.append((chat_id, text))

    sent = asyncio.run(reminder_tick(sender=sender, now=_future(120)))

    assert sent == 0
    assert calls == []
    assert len(reminders.list_reminders("pending")) == 1


def test_reminder_api(client: TestClient):
    message_id = _message("API 提醒")
    when = _future(120).isoformat()

    created = client.post(f"/api/messages/{message_id}/reminder", json={"remind_at": when})
    assert created.status_code == 200
    body = created.json()
    assert body["message_id"] == message_id

    listed = client.get("/api/reminders?status=pending&limit=10")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]

    assert client.get("/api/reminders?status=bogus").status_code == 400
    assert (
        client.post(f"/api/messages/{message_id}/reminder", json={}).status_code == 400
    )
    assert (
        client.post(
            f"/api/messages/{message_id}/reminder", json={"remind_at": "not-a-date"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/messages/{message_id}/reminder",
            json={"remind_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()},
        ).status_code
        == 400
    )
    assert (
        client.post("/api/messages/99999/reminder", json={"remind_at": _future().isoformat()}).status_code
        == 404
    )

    deleted = client.delete(f"/api/reminders/{body['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True}
    assert client.delete(f"/api/reminders/{body['id']}").status_code == 404


def test_bulk_delete_reminders_api(client: TestClient):
    message_id = _message("批量提醒")
    first = reminders.create_reminder(message_id, _future(120).isoformat())
    second = reminders.create_reminder(message_id, _future(240).isoformat())
    keep = reminders.create_reminder(message_id, _future(360).isoformat())

    response = client.post(
        "/api/reminders/bulk-delete",
        json={"ids": [first["id"], second["id"], first["id"]]},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "deleted": 2}
    assert [item["id"] for item in reminders.list_reminders("pending")] == [keep["id"]]

    assert client.post("/api/reminders/bulk-delete", json={"ids": []}).status_code == 400
    assert client.post("/api/reminders/bulk-delete", json={"ids": ["x"]}).status_code == 400
    assert client.post("/api/reminders/bulk-delete", json={"ids": [True]}).status_code == 400
