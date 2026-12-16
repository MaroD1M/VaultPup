"""整理功能：标签、收藏、备注、文件夹与消息详情。"""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import org_repo, repository
from vaultpup.db.models import Message
from vaultpup.db.session import session_scope
from vaultpup.dto import MessageData
from vaultpup.web.auth import require_user
from vaultpup.web.org_routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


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


def test_tag_create_is_idempotent(client: TestClient):
    first = client.post("/api/tags", json={"name": "工作", "color": "#ff0000"})
    assert first.status_code == 200
    tag = first.json()
    assert tag["name"] == "工作"
    assert tag["color"] == "#ff0000"

    again = client.post("/api/tags", json={"name": "工作"})
    assert again.status_code == 200
    assert again.json()["id"] == tag["id"]

    assert client.post("/api/tags", json={"name": "  "}).status_code == 400
    items = client.get("/api/tags").json()["items"]
    assert [t["name"] for t in items] == ["工作"]


def test_set_tags_overwrites_and_dedupes(client: TestClient):
    message_id = _message()
    resp = client.post(
        f"/api/messages/{message_id}/tags",
        json={"tags": ["a", "b", "a", "  b  "]},
    )
    assert resp.status_code == 200
    assert [t["name"] for t in resp.json()["tags"]] == ["a", "b"]

    detail = client.get(f"/api/messages/{message_id}").json()
    assert [t["name"] for t in detail["tags"]] == ["a", "b"]

    resp = client.post(f"/api/messages/{message_id}/tags", json={"tags": ["c"]})
    assert [t["name"] for t in resp.json()["tags"]] == ["c"]

    resp = client.post(f"/api/messages/{message_id}/tags", json={"tags": []})
    assert resp.status_code == 200
    assert resp.json()["tags"] == []
    assert client.get(f"/api/messages/{message_id}").json()["tags"] == []

    assert client.post("/api/messages/9999/tags", json={"tags": ["x"]}).status_code == 404
    assert client.post(f"/api/messages/{message_id}/tags", json={"tags": "x"}).status_code == 400


def test_favorite_toggle_and_list(client: TestClient):
    message_id = _message()
    assert client.get("/api/favorites").json()["items"] == []

    on = client.post(f"/api/messages/{message_id}/favorite")
    assert on.status_code == 200
    assert on.json() == {"message_id": message_id, "is_favorite": True}

    items = client.get("/api/favorites").json()["items"]
    assert [m["id"] for m in items] == [message_id]
    assert client.get(f"/api/messages/{message_id}").json()["is_favorite"] is True

    off = client.post(f"/api/messages/{message_id}/favorite")
    assert off.json() == {"message_id": message_id, "is_favorite": False}
    assert client.get("/api/favorites").json()["items"] == []
    assert client.post("/api/messages/9999/favorite").status_code == 404


def test_note_upsert_and_clear(client: TestClient):
    message_id = _message()
    assert client.put(f"/api/messages/{message_id}/note", json={"body": "  备注  "}).json() == {
        "message_id": message_id,
        "note": "  备注  ",
    }
    assert client.get(f"/api/messages/{message_id}").json()["note"] == "  备注  "

    assert client.put(f"/api/messages/{message_id}/note", json={"body": "更新"}).json()["note"] == "更新"
    assert client.get(f"/api/messages/{message_id}").json()["note"] == "更新"

    assert client.put(f"/api/messages/{message_id}/note", json={"body": ""}).json()["note"] is None
    assert client.get(f"/api/messages/{message_id}").json()["note"] is None

    assert client.put("/api/messages/9999/note", json={"body": "x"}).status_code == 404
    assert client.put(f"/api/messages/{message_id}/note", json={}).status_code == 400
    assert client.put(f"/api/messages/{message_id}/note", json={"body": 1}).status_code == 400


def test_folder_create_add_and_delete(client: TestClient):
    parent = client.post("/api/folders", json={"name": "资料"}).json()
    assert parent["name"] == "资料"
    assert parent["message_count"] == 0

    child = client.post(
        "/api/folders", json={"name": "子目录", "parent_id": parent["id"]}
    ).json()
    assert child["parent_id"] == parent["id"]

    assert client.post("/api/folders", json={"name": ""}).status_code == 400
    assert client.post("/api/folders", json={"name": "x", "parent_id": 9999}).status_code == 404

    first = _message("one")
    second = _message("two")
    resp = client.post(
        f"/api/folders/{parent['id']}/messages",
        json={"message_ids": [first, second, first]},
    )
    assert resp.status_code == 200
    assert resp.json() == {"folder_id": parent["id"], "added": 2}

    again = client.post(
        f"/api/folders/{parent['id']}/messages", json={"message_ids": [first]}
    )
    assert again.json()["added"] == 0

    folders = {f["id"]: f for f in client.get("/api/folders").json()["items"]}
    assert folders[parent["id"]]["message_count"] == 2
    assert folders[child["id"]]["parent_id"] == parent["id"]

    assert (
        client.post(
            f"/api/folders/{parent['id']}/messages", json={"message_ids": [9999]}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/folders/{parent['id']}/messages", json={"message_ids": ["x"]}
        ).status_code
        == 400
    )
    assert client.post("/api/folders/9999/messages", json={"message_ids": []}).status_code == 404

    assert client.delete(f"/api/folders/{parent['id']}").json() == {"ok": True}
    assert client.delete(f"/api/folders/{parent['id']}").status_code == 404
    folders = {f["id"]: f for f in client.get("/api/folders").json()["items"]}
    assert folders[child["id"]]["parent_id"] is None


def test_message_detail_fields(client: TestClient):
    message_id = _message("详情")
    client.post(f"/api/messages/{message_id}/tags", json={"tags": ["x"]})
    client.post(f"/api/messages/{message_id}/favorite")
    client.put(f"/api/messages/{message_id}/note", json={"body": "note"})

    detail = client.get(f"/api/messages/{message_id}").json()
    assert detail["id"] == message_id
    assert detail["content_type"] == "text"
    assert detail["text"] == "详情"
    assert detail["media"] == []
    assert [t["name"] for t in detail["tags"]] == ["x"]
    assert detail["is_favorite"] is True
    assert detail["note"] == "note"

    assert client.get("/api/messages/9999").status_code == 404


def test_repository_functions_directly():
    message_id = _message()
    assert org_repo.create_tag("direct")["name"] == "direct"
    assert [t["name"] for t in org_repo.set_message_tags(message_id, ["direct"])] == ["direct"]
    assert org_repo.toggle_favorite(message_id) is True
    assert [m.id for m in org_repo.list_favorites()] == [message_id]
    assert org_repo.upsert_note(message_id, "body") == "body"
    folder = org_repo.create_folder("f")
    assert org_repo.add_messages_to_folder(folder["id"], [message_id]) == 1
    assert org_repo.list_folders()[0]["message_count"] == 1
    detail = org_repo.get_message_detail(message_id)
    assert detail is not None
    assert detail["note"] == "body"
    assert detail["is_favorite"] is True


def _set_message_date(message_id: int, date: datetime) -> None:
    with session_scope() as db:
        db.get(Message, message_id).date = date


def test_list_messages_by_tag_order_and_limit(client: TestClient):
    tag = client.post("/api/tags", json={"name": "浏览"}).json()
    ids = [_message(f"tag-{i}") for i in range(3)]
    for message_id in ids:
        client.post(f"/api/messages/{message_id}/tags", json={"tags": ["浏览"]})

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    for offset, message_id in enumerate(ids):
        _set_message_date(message_id, base + timedelta(days=len(ids) - offset))

    items = client.get(f"/api/tags/{tag['id']}/messages").json()["items"]
    assert [m["id"] for m in items] == ids
    assert all(m["media"] == [] for m in items)

    limited = client.get(f"/api/tags/{tag['id']}/messages?limit=2").json()["items"]
    assert [m["id"] for m in limited] == ids[:2]

    assert len(client.get(f"/api/tags/{tag['id']}/messages?limit=0").json()["items"]) == 1
    assert len(client.get(f"/api/tags/{tag['id']}/messages?limit=999").json()["items"]) == 3

    assert client.get("/api/tags/9999/messages").status_code == 404


def test_list_messages_by_folder_order_and_limit(client: TestClient):
    folder = client.post("/api/folders", json={"name": "收纳"}).json()
    first = _message("folder-one")
    second = _message("folder-two")
    client.post(
        f"/api/folders/{folder['id']}/messages",
        json={"message_ids": [first, second]},
    )

    base = datetime(2024, 6, 1, tzinfo=timezone.utc)
    _set_message_date(first, base + timedelta(days=1))
    _set_message_date(second, base)

    items = client.get(f"/api/folders/{folder['id']}/messages").json()["items"]
    assert [m["id"] for m in items] == [first, second]

    limited = client.get(f"/api/folders/{folder['id']}/messages?limit=1").json()["items"]
    assert [m["id"] for m in limited] == [first]

    assert client.get("/api/folders/9999/messages").status_code == 404


def test_tag_folder_lookup_helpers_directly(client: TestClient):
    tag = client.post("/api/tags", json={"name": "直查"}).json()
    folder = client.post("/api/folders", json={"name": "直查目录"}).json()
    assert org_repo.get_tag(tag["id"]) == tag
    assert org_repo.get_tag(9999) is None
    assert org_repo.get_folder(folder["id"])["name"] == "直查目录"
    assert org_repo.get_folder(9999) is None


def test_folder_rename_and_move(client: TestClient):
    folder = client.post("/api/folders", json={"name": "旧名称"}).json()
    other = client.post("/api/folders", json={"name": "目标"}).json()
    message_id = _message("move-me")
    client.post(
        f"/api/folders/{folder['id']}/messages", json={"message_ids": [message_id]}
    )

    renamed = client.patch(
        f"/api/folders/{folder['id']}", json={"name": "  新名称  "}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "新名称"
    assert renamed.json()["message_count"] == 1

    moved = client.patch(
        f"/api/folders/{folder['id']}", json={"parent_id": other["id"]}
    )
    assert moved.status_code == 200
    assert moved.json()["parent_id"] == other["id"]
    assert moved.json()["name"] == "新名称"

    folders = {f["id"]: f for f in client.get("/api/folders").json()["items"]}
    assert folders[folder["id"]]["name"] == "新名称"
    assert folders[folder["id"]]["parent_id"] == other["id"]
    assert folders[folder["id"]]["message_count"] == 1

    root = client.patch(f"/api/folders/{folder['id']}", json={"parent_id": None})
    assert root.status_code == 200
    assert root.json()["parent_id"] is None


def test_folder_move_rejects_self_and_descendant_cycles(client: TestClient):
    root = client.post("/api/folders", json={"name": "根"}).json()
    child = client.post(
        "/api/folders", json={"name": "子", "parent_id": root["id"]}
    ).json()
    grandchild = client.post(
        "/api/folders", json={"name": "孙", "parent_id": child["id"]}
    ).json()

    self_ref = client.patch(
        f"/api/folders/{root['id']}", json={"parent_id": root["id"]}
    )
    assert self_ref.status_code == 400

    to_child = client.patch(
        f"/api/folders/{root['id']}", json={"parent_id": child["id"]}
    )
    assert to_child.status_code == 400

    to_grandchild = client.patch(
        f"/api/folders/{root['id']}", json={"parent_id": grandchild["id"]}
    )
    assert to_grandchild.status_code == 400

    folders = {f["id"]: f for f in client.get("/api/folders").json()["items"]}
    assert folders[root["id"]]["parent_id"] is None
    assert folders[child["id"]]["parent_id"] == root["id"]
    assert folders[grandchild["id"]]["parent_id"] == child["id"]


def test_folder_patch_validation_errors(client: TestClient):
    folder = client.post("/api/folders", json={"name": "校验"}).json()

    assert client.patch("/api/folders/9999", json={"name": "x"}).status_code == 404
    assert client.patch(
        f"/api/folders/{folder['id']}", json={"name": "   "}
    ).status_code == 400
    assert client.patch(
        f"/api/folders/{folder['id']}", json={"name": 123}
    ).status_code == 400
    assert client.patch(
        f"/api/folders/{folder['id']}", json={"parent_id": 9999}
    ).status_code == 404
    assert client.patch(
        f"/api/folders/{folder['id']}", json={"parent_id": "x"}
    ).status_code == 400

    unchanged = client.get("/api/folders").json()["items"]
    assert unchanged[0]["name"] == "校验"
    assert unchanged[0]["parent_id"] is None


def test_update_folder_repo_directly():
    parent = org_repo.create_folder("repo-parent")
    child = org_repo.create_folder("repo-child", parent["id"])
    updated = org_repo.update_folder(child["id"], name="repo-renamed")
    assert updated["name"] == "repo-renamed"
    assert updated["parent_id"] == parent["id"]
    moved = org_repo.update_folder(child["id"], parent_id=None)
    assert moved["parent_id"] is None
    with pytest.raises(LookupError):
        org_repo.update_folder(9999, name="missing")
    with pytest.raises(LookupError):
        org_repo.update_folder(child["id"], parent_id=9999)
    with pytest.raises(ValueError):
        org_repo.update_folder(child["id"], parent_id=child["id"])
