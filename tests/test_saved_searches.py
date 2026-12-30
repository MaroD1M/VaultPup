"""保存搜索与批量消息操作 API。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import org_repo, repository, saved_searches
from vaultpup.dto import MessageData
from vaultpup.web.auth import require_user
from vaultpup.web.bulk_routes import router as bulk_router
from vaultpup.web.saved_search_routes import router as saved_router


def _client(router) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _message(tg_id: int, text: str) -> int:
    account = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=-1001,
            tg_message_id=tg_id,
            content_type="text",
            text=text,
            date=datetime.now(timezone.utc),
        )
    )


def test_saved_search_crud_and_validation():
    created = saved_searches.create_saved_search(
        "新闻", "技术", {"type": "text", "chat_id": -1001}
    )
    assert created["filters"] == {"type": "text", "chat_id": -1001}
    assert [item["name"] for item in saved_searches.list_saved_searches()] == ["新闻"]

    updated = saved_searches.update_saved_search(created["id"], name="技术新闻", filters={})
    assert updated["name"] == "技术新闻"
    assert updated["filters"] == {}
    assert saved_searches.delete_saved_search(created["id"]) is True
    assert saved_searches.list_saved_searches() == []


def test_saved_search_keeps_advanced_filters():
    created = saved_searches.create_saved_search(
        "高级",
        "设计",
        {
            "type": "text",
            "date_from": "2024-01-01",
            "sender": "Alice",
            "tag_id": 2,
            "folder_id": 3,
            "has_media": True,
            "scope": "local",
        },
    )
    assert created["filters"] == {
        "type": "text",
        "date_from": "2024-01-01",
        "sender": "Alice",
        "tag_id": 2,
        "folder_id": 3,
        "has_media": True,
        "scope": "local",
    }


def test_saved_search_api():
    client = _client(saved_router)
    resp = client.post(
        "/api/saved-searches", json={"name": "频道", "query": "news", "filters": {"type": "photo"}}
    )
    assert resp.status_code == 200
    search_id = resp.json()["id"]
    assert client.get("/api/saved-searches").json()["items"][0]["name"] == "频道"
    assert client.patch(f"/api/saved-searches/{search_id}", json={"name": "频道2"}).status_code == 200
    assert client.delete(f"/api/saved-searches/{search_id}").status_code == 200


def test_bulk_actions_and_export():
    first = _message(1, "first")
    second = _message(2, "second")
    folder = org_repo.create_folder("批量")
    client = _client(bulk_router)

    ids = [first, second]
    assert client.post("/api/messages/bulk/favorite", json={"ids": ids}).status_code == 200
    assert client.post("/api/messages/bulk/tags", json={"ids": ids, "tag": "批量标签"}).status_code == 200
    assert client.post(
        "/api/messages/bulk/folders", json={"ids": ids, "folder_id": folder["id"]}
    ).status_code == 200

    export = client.post("/api/messages/bulk/export", json={"ids": ids})
    assert export.status_code == 200
    assert "first" in export.text and "second" in export.text
    assert export.headers["content-disposition"].endswith('.json"')

    package = client.post("/api/messages/bulk/export", json={"ids": ids, "format": "package"})
    assert package.status_code == 200
    assert package.headers["content-type"] == "application/zip"
    assert package.content.startswith(b"PK")

    deleted = client.post("/api/messages/bulk/delete", json={"ids": ids})
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == 2
    assert repository.get_message(first).is_deleted is True
