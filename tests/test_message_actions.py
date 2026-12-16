"""消息上下文、编辑历史、本地删除与登录限流。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from vaultpup.db import repository, share_repo
from vaultpup.db.models import Media, ShareLink
from vaultpup.db.session import session_scope
from vaultpup.dto import MediaRef, MessageData
from vaultpup.settings.service import get_settings_service
from vaultpup.web import auth_routes
from vaultpup.web.auth import hash_password, require_user
from vaultpup.web.auth_routes import router as auth_router
from vaultpup.web.org_routes import router as org_router
from vaultpup.web.routes import router as main_router


def _create(*, text: str = "old", thread_id: int | None = None, with_media: bool = False):
    account = repository.ensure_account("bot", 0)
    data = MessageData(
        account_id=account,
        source="forward",
        tg_chat_id=-1001,
        tg_message_id=7,
        content_type="photo" if with_media else "text",
        text=text,
        date=datetime.now(timezone.utc),
        message_thread_id=thread_id,
        media=[MediaRef(kind="photo", file_name="a.jpg")] if with_media else [],
    )
    return repository.upsert_message(data)


def test_edit_creates_revision_and_thread_filter(tmp_path):
    message_id = _create(text="old", thread_id=42)
    data = MessageData(
        account_id=1,
        source="forward",
        tg_chat_id=-1001,
        tg_message_id=7,
        content_type="text",
        text="new",
        date=datetime.now(timezone.utc),
        message_thread_id=42,
    )
    assert repository.update_message_content(data) == message_id
    revisions = repository.list_message_revisions(message_id)
    assert len(revisions) == 1
    assert revisions[0].text == "old"
    assert [m.id for m in repository.list_messages(thread_id=42)] == [message_id]
    assert repository.lookup_message_id(-1001, 7) == message_id


def test_soft_delete_and_purge_media_and_share(tmp_path):
    message_id = _create(with_media=True)
    blob = tmp_path / "blob.jpg"
    thumb = tmp_path / "thumb.webp"
    blob.write_bytes(b"blob")
    thumb.write_bytes(b"thumb")
    with session_scope() as db:
        media = db.scalar(select(Media).where(Media.message_id == message_id))
        media.blob_path = str(blob)
        media.thumb_path = str(thumb)
        media.status = "ready"
    share = share_repo.create_share("message", message_id)

    assert repository.soft_delete_message(message_id) is not None
    assert repository.get_message(message_id) is not None
    assert repository.get_message(message_id).is_deleted is True
    assert [m.id for m in repository.list_trash()] == [message_id]
    assert repository.restore_message(message_id) is True
    assert repository.get_message(message_id).is_deleted is False

    repository.soft_delete_message(message_id)
    result = repository.purge_message(message_id)
    assert result is not None
    assert set(result["blob_paths"]) == {str(blob)}
    assert repository.get_message(message_id) is None
    with session_scope() as db:
        assert db.get(ShareLink, share["token"]) is None


def test_message_routes_lookup_revisions_and_delete(tmp_path):
    message_id = _create(text="old", with_media=True)
    blob = tmp_path / "route-blob.jpg"
    blob.write_bytes(b"blob")
    with session_scope() as db:
        media = db.scalar(select(Media).where(Media.message_id == message_id))
        media.blob_path = str(blob)
        media.status = "ready"

    app = FastAPI()
    app.include_router(org_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    found = client.get("/api/messages/lookup?chat_id=-1001&tg_id=7")
    assert found.status_code == 200
    assert found.json()["id"] == message_id

    deleted = client.delete(f"/api/messages/{message_id}")
    assert deleted.status_code == 200
    assert deleted.json()["soft_deleted"] is True
    assert blob.exists() is True
    assert client.get(f"/api/messages/{message_id}").status_code == 404
    assert client.get("/api/trash").status_code == 200
    assert client.post(f"/api/messages/{message_id}/restore").status_code == 200
    assert client.get(f"/api/messages/{message_id}").status_code == 200
    assert client.delete(f"/api/messages/{message_id}").status_code == 200
    purged = client.delete(f"/api/messages/{message_id}/purge")
    assert purged.status_code == 200
    assert purged.json()["deleted_files"] == 1
    assert blob.exists() is False


def test_media_gif_route_for_static_sticker(tmp_path):
    from PIL import Image

    message_id = _create(with_media=True)
    blob = tmp_path / "sticker.webp"
    Image.new("RGB", (40, 40), (10, 20, 30)).save(blob, "WEBP")
    with session_scope() as db:
        media = db.scalar(select(Media).where(Media.message_id == message_id))
        media.kind = "sticker"
        media.sticker_format = "static"
        media.blob_path = str(blob)
        media.status = "ready"
        media_id = media.id

    app = FastAPI()
    app.include_router(main_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    resp = client.get(f"/media/{media_id}?format=gif")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/gif"


def test_multiple_admin_ids_are_parsed_and_deduplicated():
    svc = get_settings_service()
    svc.set_admin_tg_id("111, 222; 111")
    assert svc.get_admin_tg_ids() == [111, 222]
    assert svc.get_admin_tg_id() == 111
    svc.set_admin_tg_id("")
    assert svc.get_admin_tg_ids() == []


def test_health_reports_worker_disk_and_db_check_cli():
    from vaultpup.main import _cmd_db

    app = FastAPI()
    app.include_router(main_router)
    client = TestClient(app)

    health = client.get("/healthz").json()
    assert health["db"] is True
    assert "worker_last_seen" in health
    assert set(health["disk"]) == {"total", "free"}
    assert _cmd_db(SimpleNamespace(action="check")) == 0


def test_login_is_rate_limited_and_success_resets():
    svc = get_settings_service()
    svc.set_onboarded()
    svc.set_admin("admin", hash_password("correct-password"))
    auth_routes._login_limiter.clear()

    app = FastAPI()
    app.include_router(auth_router)
    client = TestClient(app)

    for _ in range(3):
        assert client.post(
            "/api/login", json={"username": "admin", "password": "wrong"}
        ).status_code == 401
    assert client.post(
        "/api/login", json={"username": "admin", "password": "correct-password"}
    ).status_code == 200
    for _ in range(5):
        assert client.post(
            "/api/login", json={"username": "admin", "password": "wrong"}
        ).status_code == 401
    assert client.post(
        "/api/login", json={"username": "admin", "password": "wrong"}
    ).status_code == 429
    auth_routes._login_limiter.clear()


def test_local_edit_keeps_original_and_can_revert():
    message_id = _create(text="original body")
    app = FastAPI()
    app.include_router(org_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    response = client.patch(
        f"/api/messages/{message_id}/content", json={"text": "local body"}
    )
    assert response.status_code == 200
    message = repository.get_message(message_id)
    assert message is not None
    assert message.text == "local body"
    assert message.local_edited_at is not None
    assert message.local_edited_by == "tester"
    assert len(repository.list_message_revisions(message_id)) == 1

    again = client.patch(
        f"/api/messages/{message_id}/content", json={"text": "local body 2"}
    )
    assert again.status_code == 200
    assert len(repository.list_message_revisions(message_id)) == 2

    reverted = client.post(f"/api/messages/{message_id}/revert")
    assert reverted.status_code == 200
    message = repository.get_message(message_id)
    assert message is not None
    assert message.text == "original body"
    assert message.local_edited_at is None
    assert message.local_edited_by == "tester"


def test_logout_revokes_signed_session_token():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vaultpup.web.auth import COOKIE_NAME, hash_password, session_is_valid
    from vaultpup.web.auth_routes import router as auth_router

    svc = get_settings_service()
    svc.set_onboarded()
    svc.set_admin("admin", hash_password("password123"))

    app = FastAPI()
    app.include_router(auth_router)
    client = TestClient(app)
    logged_in = client.post(
        "/api/login", json={"username": "admin", "password": "password123"}
    )
    assert logged_in.status_code == 200
    token = client.cookies.get(COOKIE_NAME)
    assert token and session_is_valid(token)

    assert client.post("/api/logout").status_code == 200
    assert not session_is_valid(token)


def test_login_rejects_non_string_credentials():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vaultpup.web.auth import hash_password
    from vaultpup.web.auth_routes import router as auth_router

    svc = get_settings_service()
    svc.set_onboarded()
    svc.set_admin("admin", hash_password("password123"))
    app = FastAPI()
    app.include_router(auth_router)
    client = TestClient(app)
    assert (
        client.post("/api/login", json={"username": "admin", "password": 123}).status_code
        == 400
    )
