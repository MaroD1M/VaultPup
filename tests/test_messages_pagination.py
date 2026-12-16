"""消息列表 cursor 分页。"""

from __future__ import annotations

import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import repository
from vaultpup.dto import MessageData
from vaultpup.web.auth import require_user
from vaultpup.web.routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


_counter = itertools.count(1)


def _message(text: str = "hello", *, chat_id: int = 1, content_type: str = "text") -> int:
    account_id = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=chat_id,
            tg_message_id=next(_counter),
            content_type=content_type,
            text=text,
        )
    )


def test_messages_cursor_pagination(client: TestClient):
    ids = [_message(f"m{i}") for i in range(5)]

    first = client.get("/api/messages?limit=2")
    assert first.status_code == 200
    body = first.json()
    assert [m["id"] for m in body["items"]] == [ids[4], ids[3]]
    assert body["next_cursor"] == ids[3]

    second = client.get(f"/api/messages?limit=2&cursor={body['next_cursor']}").json()
    assert [m["id"] for m in second["items"]] == [ids[2], ids[1]]
    assert second["next_cursor"] == ids[1]

    last = client.get(f"/api/messages?limit=2&cursor={second['next_cursor']}").json()
    assert [m["id"] for m in last["items"]] == [ids[0]]
    assert last["next_cursor"] is None


def test_messages_cursor_respects_filters(client: TestClient):
    texts = [_message("a", chat_id=1), _message("b", chat_id=2), _message("c", chat_id=1)]

    body = client.get("/api/messages?limit=1&chat_id=1").json()
    assert [m["id"] for m in body["items"]] == [texts[2]]
    assert body["next_cursor"] == texts[2]

    rest = client.get(f"/api/messages?limit=1&chat_id=1&cursor={body['next_cursor']}").json()
    assert [m["id"] for m in rest["items"]] == [texts[0]]
    assert rest["next_cursor"] is None


def test_messages_limit_is_clamped(client: TestClient):
    _message("only")
    body = client.get("/api/messages?limit=0").json()
    assert len(body["items"]) == 1
    assert body["next_cursor"] is None
