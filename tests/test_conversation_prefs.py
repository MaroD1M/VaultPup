"""会话列表置顶与手动排序：来源会话与本地会话共用。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import repository
from vaultpup.dto import MessageData
from vaultpup.web.auth import require_user
from vaultpup.web.routes import router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _seed_source(chat_id: int, title: str, message_id: int, date: datetime) -> None:
    repository.upsert_message(
        MessageData(
            account_id=repository.ensure_account("bot", 0),
            source="forward",
            tg_chat_id=chat_id,
            tg_message_id=message_id,
            content_type="text",
            text=f"message {message_id}",
            date=date,
            chat_type="channel",
            chat_title=title,
        )
    )


def test_source_pin_reorder_and_reset():
    client = _client()
    now = datetime.now(timezone.utc)
    _seed_source(-2001, "Alpha", 1, now - timedelta(minutes=3))
    _seed_source(-2002, "Beta", 2, now - timedelta(minutes=2))
    _seed_source(-2003, "Gamma", 3, now - timedelta(minutes=1))

    initial = client.get("/api/chats").json()["items"]
    assert [item["tg_chat_id"] for item in initial] == [-2003, -2002, -2001]

    pinned = client.patch("/api/conversation-prefs/source/-2001", json={"pinned": True})
    assert pinned.status_code == 200, pinned.text
    assert (
        client.put(
            "/api/conversation-prefs/source/order",
            json={"ids": [-2002, -2001], "pinned": False},
        ).status_code
        == 400
    )
    assert (
        client.put(
            "/api/conversation-prefs/source/order",
            json={"ids": [-2001, -2002], "pinned": True},
        ).status_code
        == 400
    )
    items = client.get("/api/chats").json()["items"]
    assert [item["tg_chat_id"] for item in items] == [-2001, -2003, -2002]
    assert items[0]["pinned"] is True

    reordered = client.put(
        "/api/conversation-prefs/source/order",
        json={"ids": [-2002, -2003], "pinned": False},
    )
    assert reordered.status_code == 200, reordered.text
    items = client.get("/api/chats").json()["items"]
    assert [item["tg_chat_id"] for item in items] == [-2001, -2002, -2003]

    reset = client.delete("/api/conversation-prefs/source/order")
    assert reset.status_code == 200, reset.text
    items = client.get("/api/chats").json()["items"]
    assert [item["tg_chat_id"] for item in items] == [-2001, -2003, -2002]


def test_local_thread_pin_reorder_and_delete_cleans_pref():
    client = _client()
    first = client.post("/api/local-threads", json={"title": "第一"}).json()["id"]
    second = client.post("/api/local-threads", json={"title": "第二"}).json()["id"]
    third = client.post("/api/local-threads", json={"title": "第三"}).json()["id"]

    pinned = client.patch(f"/api/conversation-prefs/local/{first}", json={"pinned": True})
    assert pinned.status_code == 200, pinned.text
    items = client.get("/api/local-threads").json()["items"]
    assert items[0]["id"] == first
    assert items[0]["pinned"] is True

    reordered = client.put(
        "/api/conversation-prefs/local/order",
        json={"ids": [third, second], "pinned": False},
    )
    assert reordered.status_code == 200, reordered.text
    items = client.get("/api/local-threads").json()["items"]
    assert [item["id"] for item in items] == [first, third, second]

    renamed = client.patch(f"/api/local-threads/{first}", json={"title": "第一改名"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["pinned"] is True

    deleted = client.delete(f"/api/local-threads/{first}")
    assert deleted.status_code == 200, deleted.text
    items = client.get("/api/local-threads").json()["items"]
    assert all(item["id"] != first for item in items)


def test_conversation_pref_validation():
    client = _client()
    assert client.patch("/api/conversation-prefs/source/999999", json={"pinned": True}).status_code == 404
    assert client.patch("/api/conversation-prefs/local/0", json={"pinned": True}).status_code == 400
    assert client.patch("/api/conversation-prefs/source/1", json={"pinned": "yes"}).status_code == 400
    assert client.put("/api/conversation-prefs/bad/order", json={"ids": [1]}).status_code == 400
    assert client.put("/api/conversation-prefs/source/order", json={"ids": []}).status_code == 400
