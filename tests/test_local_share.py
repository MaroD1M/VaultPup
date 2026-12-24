"""本地会话消息分享：链接解析与附件鉴权。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.config import get_settings
from vaultpup.db import share_repo
from vaultpup.db.models import LocalThread, LocalThreadAttachment, LocalThreadMessage
from vaultpup.db.session import session_scope
from vaultpup.web.share_routes import public_router


def _local_message() -> tuple[int, int]:
    from datetime import datetime, timezone

    directory = get_settings().data_dir / "local" / "threads" / "share"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "hello.txt"
    path.write_bytes(b"local share")
    with session_scope() as db:
        thread = LocalThread(title="分享")
        db.add(thread)
        db.flush()
        message = LocalThreadMessage(
            thread_id=thread.id,
            author="admin",
            text="本地分享内容",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            attachments=[
                LocalThreadAttachment(
                    file_name="hello.txt",
                    mime="text/plain",
                    size_bytes=12,
                    storage_path=str(path),
                )
            ],
        )
        db.add(message)
        db.flush()
        return message.id, message.attachments[0].id


def test_local_message_share_payload_and_media():
    message_id, attachment_id = _local_message()
    link = share_repo.create_share("local_message", message_id)
    data = share_repo.resolve_share(link["token"])
    assert data is not None
    assert data["scope_type"] == "local_message"
    assert data["messages"][0]["text"] == "本地分享内容"
    assert data["messages"][0]["media"][0]["id"] == attachment_id
    row = share_repo.share_media(link["token"], attachment_id)
    assert row is not None
    assert Path(getattr(row, "storage_path")).read_bytes() == b"local share"
    assert share_repo.share_media(link["token"], 999999) is None

    app = FastAPI()
    app.include_router(public_router)
    client = TestClient(app)
    public = client.get(f"/api/public/share/{link['token']}")
    assert public.status_code == 200
    assert public.json()["messages"][0]["text"] == "本地分享内容"
    media = client.get(f"/api/public/share/{link['token']}/media/{attachment_id}")
    assert media.status_code == 200
    assert media.content == b"local share"

    listing = share_repo.list_shares()
    assert listing["summary"]["total"] == 1
    preview = listing["items"][0]["preview"]
    assert listing["items"][0]["source_available"] is True
    assert preview["text"] == "本地分享内容"
    assert preview["author"] == "admin"
    assert preview["attachment_count"] == 1
    assert preview["thread_id"] is not None


def test_local_message_share_rejects_missing_scope():
    try:
        share_repo.create_share("local_message", 999999)
    except LookupError:
        pass
    else:
        raise AssertionError("missing local message should fail")
