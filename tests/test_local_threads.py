"""纯本地会话 API：创建、消息、附件与删除。"""

from __future__ import annotations

from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from vaultpup.config import get_settings
from vaultpup.db import search
from vaultpup.db.session import get_engine
from vaultpup.web.auth import require_user
from vaultpup.web.local_routes import router as local_router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(local_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_local_thread_message_and_attachment_flow():
    client = _client()
    created = client.post("/api/local-threads", json={"title": "本地笔记"})
    assert created.status_code == 200, created.text
    thread = created.json()
    assert thread["title"] == "本地笔记"

    message = client.post(
        f"/api/local-threads/{thread['id']}/messages/upload",
        data={"text": "第一条消息"},
        files={"files": ("note.txt", b"thread-body", "text/plain")},
    )
    assert message.status_code == 200, message.text
    payload = message.json()
    assert payload["text"] == "第一条消息"
    assert payload["attachments"][0]["file_name"] == "note.txt"

    listed = client.get(f"/api/local-threads/{thread['id']}/messages")
    assert listed.status_code == 200
    assert [item["text"] for item in listed.json()["items"]] == ["第一条消息"]

    appended = client.post(
        f"/api/local-messages/{payload['id']}/attachments",
        files={"files": ("extra.txt", b"extra-body", "text/plain")},
    )
    assert appended.status_code == 200, appended.text
    assert len(appended.json()["attachments"]) == 2

    files = list((get_settings().data_dir / "local" / "threads" / str(thread["id"])).iterdir())
    assert len(files) == 2
    assert {path.read_bytes() for path in files} == {b"thread-body", b"extra-body"}

    attachment = appended.json()["attachments"][0]
    downloaded = client.get(f"/api/local-thread-attachments/{attachment['id']}")
    assert downloaded.status_code == 200
    assert downloaded.content == b"thread-body"

    threads = client.get("/api/local-threads")
    assert threads.status_code == 200
    assert threads.json()["items"][0]["message_count"] == 1

    deleted = client.delete(f"/api/local-threads/{thread['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["soft_deleted"] is True
    assert all(path.exists() for path in files)
    assert client.get("/api/local-threads").json()["items"] == []
    assert client.get(f"/api/local-threads/{thread['id']}/messages").status_code == 404
    assert client.get(f"/api/local-thread-attachments/{attachment['id']}").status_code == 404

    trash = client.get("/api/trash/local")
    assert trash.status_code == 200
    thread_trash = [row for row in trash.json()["items"] if row["kind"] == "local_thread"]
    assert [row["id"] for row in thread_trash] == [thread["id"]]
    assert thread_trash[0]["title"] == "本地笔记"

    restored = client.post(f"/api/local-threads/{thread['id']}/restore")
    assert restored.status_code == 200
    assert [item["id"] for item in client.get("/api/local-threads").json()["items"]] == [thread["id"]]
    assert client.get(f"/api/local-thread-attachments/{attachment['id']}").status_code == 200

    assert client.delete(f"/api/local-threads/{thread['id']}").status_code == 200
    purged = client.delete(f"/api/local-threads/{thread['id']}/purge")
    assert purged.status_code == 200
    assert purged.json()["deleted_files"] == 2
    assert all(not path.exists() for path in files)
    assert client.get("/api/trash/local").json()["items"] == []


def test_local_thread_reply_edit_and_search():
    client = _client()
    thread = client.post("/api/local-threads", json={"title": "引用"}).json()
    tid = thread["id"]
    first = client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "原始消息"},
    )
    assert first.status_code == 200, first.text
    first_message = first.json()

    reply = client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "回复内容", "reply_to_id": str(first_message["id"])},
    )
    assert reply.status_code == 200, reply.text
    reply_payload = reply.json()
    assert reply_payload["reply_to_id"] == first_message["id"]
    assert reply_payload["reply_snapshot"] == "原始消息"

    edited = client.patch(
        f"/api/local-messages/{reply_payload['id']}",
        json={"text": "修改后的回复"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["text"] == "修改后的回复"

    search.ensure_index(get_engine())
    fts_search = client.get(f"/api/local-threads/{tid}/messages", params={"q": "修改后"})
    assert fts_search.status_code == 200
    assert [item["id"] for item in fts_search.json()["items"]] == [reply_payload["id"]]

    searched = client.get(f"/api/local-threads/{tid}/messages", params={"q": "修改"})
    assert searched.status_code == 200
    assert [item["id"] for item in searched.json()["items"]] == [reply_payload["id"]]

    global_search = client.get("/api/local-search", params={"q": "原始"})
    assert global_search.status_code == 200
    assert global_search.json()["items"][0]["thread_title"] == "引用"


def test_local_thread_image_gets_thumbnail():
    client = _client()
    thread = client.post("/api/local-threads", json={"title": "缩略图"}).json()
    buf = BytesIO()
    Image.new("RGB", (8, 8), (220, 40, 40)).save(buf, format="PNG")
    message = client.post(
        f"/api/local-threads/{thread['id']}/messages/upload",
        data={"text": "图片"},
        files={"files": ("photo.png", buf.getvalue(), "image/png")},
    )
    assert message.status_code == 200, message.text
    attachment = message.json()["attachments"][0]
    assert attachment["thumb_url"]
    thumb = client.get(attachment["thumb_url"])
    assert thumb.status_code == 200
    assert thumb.headers["content-type"].startswith("image/webp")


def test_local_thread_message_requires_content():
    client = _client()
    thread = client.post("/api/local-threads", json={"title": "空"}).json()
    response = client.post(
        f"/api/local-threads/{thread['id']}/messages/upload",
        data={"text": ""},
    )
    assert response.status_code == 400


def test_local_message_delete_moves_to_trash_and_restores():
    client = _client()
    thread = client.post("/api/local-threads", json={"title": "回收站"}).json()
    tid = thread["id"]
    first = client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "保留消息"},
    ).json()
    second = client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "待删除消息"},
    ).json()

    deleted = client.delete(f"/api/local-messages/{second['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["soft_deleted"] is True
    listed = client.get(f"/api/local-threads/{tid}/messages").json()
    assert [item["id"] for item in listed["items"]] == [first["id"]]
    assert client.get("/api/local-threads").json()["items"][0]["message_count"] == 1
    assert client.patch(f"/api/local-messages/{second['id']}", json={"text": "x"}).status_code == 404
    assert client.get("/api/local-search", params={"q": "待删除"}).json()["items"] == []

    trash = client.get("/api/trash/local").json()["items"]
    local_messages = [row for row in trash if row["kind"] == "local_message"]
    assert [row["id"] for row in local_messages] == [second["id"]]
    assert local_messages[0]["thread_title"] == "回收站"

    restored = client.post(f"/api/local-messages/{second['id']}/restore")
    assert restored.status_code == 200
    listed = client.get(f"/api/local-threads/{tid}/messages").json()
    assert [item["id"] for item in listed["items"]] == [first["id"], second["id"]]

    assert client.delete(f"/api/local-messages/{second['id']}").status_code == 200
    purged = client.delete(f"/api/local-messages/{second['id']}/purge")
    assert purged.status_code == 200
    assert client.get("/api/trash/local").json()["items"] == []


def test_local_thread_purge_with_reply_chain_cleans_files():
    client = _client()
    thread = client.post("/api/local-threads", json={"title": "引用清理"}).json()
    tid = thread["id"]
    first = client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "根消息"},
        files={"files": ("a.txt", b"root", "text/plain")},
    ).json()
    client.post(
        f"/api/local-threads/{tid}/messages/upload",
        data={"text": "引用回复", "reply_to_id": str(first["id"])},
        files={"files": ("b.txt", b"reply", "text/plain")},
    ).json()
    folder = get_settings().data_dir / "local" / "threads" / str(tid)
    files = list(folder.iterdir())
    assert len(files) == 2

    assert client.delete(f"/api/local-messages/{first['id']}").status_code == 200
    assert client.delete(f"/api/local-threads/{tid}").status_code == 200
    purged = client.delete(f"/api/local-threads/{tid}/purge")
    assert purged.status_code == 200
    assert purged.json()["deleted_files"] == 2
    assert not folder.exists()
    assert client.get("/api/trash/local").json()["items"] == []
