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
    assert all(not path.exists() for path in files)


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
