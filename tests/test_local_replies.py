"""本地回复 API：文本、附件落盘、读取与删除。"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.config import get_settings
from vaultpup.db import repository
from vaultpup.db.models import Message
from vaultpup.db.session import session_scope
from vaultpup.dto import MessageData
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.local_routes import router as local_router


def _message() -> int:
    account = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=-1001,
            tg_message_id=11,
            content_type="text",
            text="hello",
            date=datetime.now(timezone.utc),
        )
    )


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(local_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_local_reply_text_and_attachment_flow():
    message_id = _message()
    client = _client()
    payload = base64.b64encode(b"fake-png-bytes").decode("ascii")

    created = client.post(
        f"/api/messages/{message_id}/local-replies",
        json={
            "text": "本地回复",
            "attachments": [
                {"name": "截图.png", "mime": "image/png", "data_base64": payload}
            ],
        },
    )
    assert created.status_code == 200, created.text
    reply = created.json()
    assert reply["text"] == "本地回复"
    assert reply["author"] == "tester"
    assert len(reply["attachments"]) == 1

    attachment = reply["attachments"][0]
    path = get_settings().data_dir / "local" / "attachments"
    files = list(path.iterdir())
    assert len(files) == 1
    assert files[0].read_bytes() == b"fake-png-bytes"

    listed = client.get(f"/api/messages/{message_id}/local-replies")
    assert listed.status_code == 200
    assert [item["text"] for item in listed.json()["items"]] == ["本地回复"]

    downloaded = client.get(f"/api/local-attachments/{attachment['id']}")
    assert downloaded.status_code == 200
    assert downloaded.content == b"fake-png-bytes"

    deleted = client.delete(f"/api/local-replies/{reply['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["soft_deleted"] is True
    assert Path(files[0]).exists()
    assert client.get(f"/api/local-attachments/{attachment['id']}").status_code == 404
    assert client.get(f"/api/messages/{message_id}/local-replies").json()["items"] == []

    trash = client.get("/api/trash/local")
    assert trash.status_code == 200
    local_replies = [row for row in trash.json()["items"] if row["kind"] == "local_reply"]
    assert [row["id"] for row in local_replies] == [reply["id"]]

    restored = client.post(f"/api/local-replies/{reply['id']}/restore")
    assert restored.status_code == 200
    assert [item["text"] for item in client.get(f"/api/messages/{message_id}/local-replies").json()["items"]] == ["本地回复"]
    assert client.get(f"/api/local-attachments/{attachment['id']}").status_code == 200

    assert client.delete(f"/api/local-replies/{reply['id']}").status_code == 200
    purged = client.delete(f"/api/local-replies/{reply['id']}/purge")
    assert purged.status_code == 200
    assert purged.json()["deleted_files"] == 1
    assert not Path(files[0]).exists()
    assert client.get("/api/trash/local").json()["items"] == []


def test_message_purge_removes_local_attachment_files():
    message_id = _message()
    client = _client()
    payload = base64.b64encode(b"purge-me").decode("ascii")
    created = client.post(
        f"/api/messages/{message_id}/local-replies",
        json={"attachments": [{"name": "a.png", "mime": "image/png", "data_base64": payload}]},
    )
    assert created.status_code == 200, created.text
    files = list((get_settings().data_dir / "local" / "attachments").iterdir())
    assert len(files) == 1

    repository.soft_delete_message(message_id)
    with session_scope() as db:
        db.get(Message, message_id).deleted_at = datetime.now(timezone.utc) - timedelta(days=2)
    result = repository.purge_expired_trash(1)
    assert result["purged"] == 1
    assert not Path(files[0]).exists()


def test_local_reply_multipart_upload():
    message_id = _message()
    client = _client()
    response = client.post(
        f"/api/messages/{message_id}/local-replies/upload",
        data={"text": "上传"},
        files={"files": ("note.txt", b"streamed-body", "text/plain")},
    )
    assert response.status_code == 200, response.text
    reply = response.json()
    assert reply["text"] == "上传"
    assert reply["attachments"][0]["file_name"] == "note.txt"
    path = Path(get_settings().data_dir / "local" / "attachments")
    assert list(path.iterdir())[0].read_bytes() == b"streamed-body"


def test_local_reply_respects_configured_file_limit():
    message_id = _message()
    client = _client()
    get_settings_service().set_plain("local_upload_max_files", "1")
    payload = base64.b64encode(b"a").decode("ascii")
    response = client.post(
        f"/api/messages/{message_id}/local-replies",
        json={
            "attachments": [
                {"name": "a.png", "mime": "image/png", "data_base64": payload},
                {"name": "b.png", "mime": "image/png", "data_base64": payload},
            ]
        },
    )
    assert response.status_code == 400


def test_local_reply_exposes_author_profile_identity():
    from vaultpup.db import users
    from vaultpup.web.auth import hash_password

    users.upsert_admin("admin", hash_password("password123"))
    user = users.get_primary()
    assert user is not None
    users.update_profile(user.id, username="admin", display_name="档案管理员")

    message_id = _message()
    client = _client()
    created = client.post(
        f"/api/messages/{message_id}/local-replies",
        json={"text": "作者信息"},
    )
    assert created.status_code == 200, created.text
    reply = created.json()
    assert reply["author_display_name"] == "档案管理员"
    assert reply["author_user_id"] == user.id


def test_local_replies_batch_endpoint():
    message_id = _message()
    client = _client()
    created = client.post(
        f"/api/messages/{message_id}/local-replies",
        json={"text": "批量读取"},
    )
    assert created.status_code == 200, created.text
    batch = client.get("/api/local-replies", params={"message_ids": f"{message_id},999999"})
    assert batch.status_code == 200
    assert [item["text"] for item in batch.json()["items"]] == ["批量读取"]


def test_local_reply_requires_text_or_files():
    message_id = _message()
    client = _client()
    response = client.post(f"/api/messages/{message_id}/local-replies", json={})
    assert response.status_code == 400
