"""来源聊天聚合：chats 表写入与 /api/chats。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import repository
from vaultpup.dto import MessageData
from vaultpup.web.auth import require_user
from vaultpup.web.routes import router


def _message(
    *,
    chat_id: int,
    message_id: int,
    title: str | None,
    date: datetime,
    text: str | None = "hello",
    caption: str | None = None,
    content_type: str = "text",
    sender_name: str | None = None,
) -> MessageData:
    return MessageData(
        account_id=repository.ensure_account("bot", 0),
        source="forward",
        tg_chat_id=chat_id,
        tg_message_id=message_id,
        content_type=content_type,
        text=text,
        caption=caption,
        sender_name=sender_name,
        date=date,
        chat_type="channel",
        chat_title=title,
        chat_username="demo",
    )


def test_source_chats_aggregate_and_update_title():
    now = datetime.now(timezone.utc)
    repository.upsert_message(
        _message(chat_id=-1001, message_id=1, title="旧标题", date=now - timedelta(minutes=2))
    )
    repository.upsert_message(
        _message(chat_id=-1001, message_id=2, title="新标题", date=now)
    )
    repository.upsert_message(
        _message(chat_id=-1002, message_id=3, title="另一个", date=now - timedelta(minutes=5))
    )

    items = repository.list_source_chats()

    assert [item["tg_chat_id"] for item in items] == [-1001, -1002]
    latest = items[0]
    assert latest["message_count"] == 2
    assert latest["title"] == "新标题"
    assert latest["username"] == "demo"
    assert latest["last_date"] is not None


def test_source_chats_include_latest_message_preview():
    older = datetime(2024, 1, 1, 8, 0, tzinfo=timezone.utc)
    latest = datetime(2024, 1, 2, 9, 30, tzinfo=timezone.utc)
    repository.upsert_message(
        _message(
            chat_id=-3001,
            message_id=1,
            title="摘要频道",
            date=older,
            text="旧消息",
            sender_name="Alice",
        )
    )
    repository.upsert_message(
        _message(
            chat_id=-3001,
            message_id=2,
            title="摘要频道",
            date=latest,
            text=None,
            caption="最新图片说明",
            content_type="photo",
            sender_name="Bob",
        )
    )

    items = repository.list_source_chats()
    item = next(entry for entry in items if entry["tg_chat_id"] == -3001)

    assert item["message_count"] == 2
    assert item["last_text"] is None
    assert item["last_caption"] == "最新图片说明"
    assert item["last_content_type"] == "photo"
    assert item["last_sender_name"] == "Bob"
    assert item["last_date"] is not None
    assert datetime.fromisoformat(item["last_date"]).date() == latest.date()


def test_chats_endpoint_requires_user_and_returns_items():
    repository.upsert_message(
        _message(
            chat_id=-2001,
            message_id=1,
            title="频道",
            date=datetime.now(timezone.utc),
        )
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    res = client.get("/api/chats")

    assert res.status_code == 200
    items = res.json()["items"]
    assert items[0]["tg_chat_id"] == -2001
    assert items[0]["title"] == "频道"
    assert items[0]["last_text"] == "hello"
    assert items[0]["last_caption"] is None
    assert items[0]["last_content_type"] == "text"
    assert items[0]["last_sender_name"] is None
