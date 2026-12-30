"""只读分享链接：管理路由、公开读取、过期/撤销与媒体范围校验。"""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from vaultpup.db import org_repo, repository, share_repo
from vaultpup.db.models import Media, Message, ShareLink, utcnow
from vaultpup.db.session import session_scope
from vaultpup.dto import MediaRef, MessageData
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import COOKIE_NAME, create_session, hash_password, require_user
from vaultpup.web.csrf import CSRF_COOKIE_NAME, CSRFMiddleware
from vaultpup.web.share_routes import public_router, router

_counter = itertools.count(1)


@pytest.fixture
def auth_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


@pytest.fixture
def public_client() -> TestClient:
    app = FastAPI()
    app.include_router(public_router)
    return TestClient(app)


def _csrf_headers(client: TestClient) -> dict[str, str]:
    assert client.get("/api/share").status_code == 200
    token = client.cookies.get(CSRF_COOKIE_NAME)
    assert token
    return {"X-CSRF-Token": token}


def _message(text: str = "hello", *, with_media: bool = False, tmp_path=None):
    account_id = repository.ensure_account("bot", 0)
    refs = [MediaRef(kind="photo", mime="image/jpeg", file_name="a.jpg")] if with_media else []
    message_id = repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=1,
            tg_message_id=next(_counter),
            content_type="photo" if with_media else "text",
            text=text,
            media=refs,
        )
    )
    media_id = None
    if with_media and tmp_path is not None:
        blob = tmp_path / f"blob-{message_id}.jpg"
        thumb = tmp_path / f"thumb-{message_id}.webp"
        blob.write_bytes(b"image-bytes")
        thumb.write_bytes(b"thumb-bytes")
        with session_scope() as db:
            media = db.scalar(select(Media).where(Media.message_id == message_id))
            media.blob_path = str(blob)
            media.thumb_path = str(thumb)
            media.status = "ready"
            media_id = media.id
    return message_id, media_id


def _set_date(message_id: int, value: datetime) -> None:
    with session_scope() as db:
        db.get(Message, message_id).date = value


def _create_share(client: TestClient, scope_type: str, scope_id: int, **extra) -> dict:
    headers = _csrf_headers(client)
    resp = client.post(
        "/api/share",
        json={"scope_type": scope_type, "scope_id": scope_id, **extra},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_create_list_revoke_message_share(auth_client: TestClient):
    message_id, _ = _message()

    created = _create_share(auth_client, "message", message_id)
    assert created["scope_type"] == "message"
    assert created["scope_id"] == message_id
    assert created["expires_at"] is None
    assert len(created["token"]) >= 40

    items = auth_client.get("/api/share").json()["items"]
    assert [item["token"] for item in items] == [created["token"]]
    assert items[0]["scope_type"] == "message"
    assert items[0]["scope_id"] == message_id
    assert items[0]["created_at"] is not None

    headers = _csrf_headers(auth_client)
    short_pw = auth_client.post(
        "/api/share",
        json={"scope_type": "message", "scope_id": message_id, "password": "123"},
        headers=headers,
    )
    assert short_pw.status_code == 400

    with_expiry = _create_share(auth_client, "message", message_id, expires_in=60)
    assert with_expiry["expires_at"] is not None

    headers = _csrf_headers(auth_client)
    assert (
        auth_client.post(
            "/api/share",
            json={"scope_type": "chat", "scope_id": message_id},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/share",
            json={"scope_type": "message", "scope_id": message_id, "expires_in": 0},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/share",
            json={
                "scope_type": "message",
                "scope_id": message_id,
                "expires_in": 365 * 24 * 3600 + 1,
            },
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/share",
            json={"scope_type": "message", "scope_id": 999999},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        auth_client.post(
            "/api/share",
            json={"scope_type": "folder", "scope_id": 999999},
            headers=headers,
        ).status_code
        == 404
    )

    assert (
        auth_client.delete(f"/api/share/{created['token']}", headers=headers).json()
        == {"ok": True}
    )
    assert (
        auth_client.delete(f"/api/share/{created['token']}", headers=headers).status_code
        == 404
    )
    remaining = auth_client.get("/api/share").json()["items"]
    assert [item["token"] for item in remaining] == [with_expiry["token"]]


def test_public_read_message_and_folder(auth_client: TestClient, public_client: TestClient):
    folder = org_repo.create_folder("分享夹")
    first, _ = _message("one")
    second, _ = _message("two")
    org_repo.add_messages_to_folder(folder["id"], [first, second])
    _set_date(first, datetime(2024, 1, 2, tzinfo=timezone.utc))
    _set_date(second, datetime(2024, 1, 1, tzinfo=timezone.utc))

    folder_share = _create_share(auth_client, "folder", folder["id"])
    body = public_client.get(f"/api/public/share/{folder_share['token']}").json()
    assert body["scope_type"] == "folder"
    assert body["scope_id"] == folder["id"]
    assert [m["id"] for m in body["messages"]] == [first, second]
    assert all("media" in m for m in body["messages"])
    assert all("blob_path" not in m for m in body["messages"])

    message_share = _create_share(auth_client, "message", first)
    single = public_client.get(f"/api/public/share/{message_share['token']}").json()
    assert single["scope_type"] == "message"
    assert single["scope_id"] == first
    assert [m["id"] for m in single["messages"]] == [first]


def test_share_list_preview_status_and_summary(auth_client: TestClient):
    long_text = "preview " * 40
    message_id, _ = _message(long_text)
    folder = org_repo.create_folder("资料夹")
    first, _ = _message("folder one")
    second, _ = _message("folder two")
    org_repo.add_messages_to_folder(folder["id"], [first, second])
    deleted_message, _ = _message("gone")
    with session_scope() as db:
        db.get(Message, deleted_message).is_deleted = True

    active = _create_share(auth_client, "message", message_id)
    folder_share = _create_share(auth_client, "folder", folder["id"])
    gone = _create_share(auth_client, "message", deleted_message)
    expired = _create_share(auth_client, "message", message_id)
    with session_scope() as db:
        db.get(ShareLink, expired["token"]).expires_at = utcnow() - timedelta(seconds=1)

    payload = auth_client.get("/api/share").json()
    items = {item["token"]: item for item in payload["items"]}
    assert payload["summary"] == {"total": 4, "active": 3, "expired": 1, "views": 0}

    message_item = items[active["token"]]
    assert message_item["status"] == "active"
    assert message_item["source_available"] is True
    preview = message_item["preview"]
    assert preview["content_type"] == "text"
    assert preview["text"].startswith("preview preview")
    assert preview["text"].endswith("…")
    assert len(preview["text"]) <= 160
    assert preview["date"] is not None

    folder_item = items[folder_share["token"]]
    assert folder_item["status"] == "active"
    assert folder_item["source_available"] is True
    assert folder_item["preview"] == {"name": "资料夹", "message_count": 2}

    gone_item = items[gone["token"]]
    assert gone_item["status"] == "active"
    assert gone_item["source_available"] is False
    assert gone_item["preview"] is None

    expired_item = items[expired["token"]]
    assert expired_item["status"] == "expired"
    assert expired_item["source_available"] is True
    assert expired_item["preview"]["text"].startswith("preview preview")


def test_share_password_and_view_count(
    auth_client: TestClient, public_client: TestClient, tmp_path
):
    message_id, media_id = _message("protected", with_media=True, tmp_path=tmp_path)
    created = _create_share(auth_client, "message", message_id, password="secret")
    token = created["token"]
    assert created["password_protected"] is True

    assert public_client.get(f"/api/public/share/{token}").status_code == 401
    assert (
        public_client.get(
            f"/api/public/share/{token}", headers={"X-Share-Password": "wrong"}
        ).status_code
        == 401
    )
    assert (
        public_client.get(
            f"/api/public/share/{token}/media/{media_id}"
        ).status_code
        == 401
    )

    resp = public_client.get(
        f"/api/public/share/{token}", headers={"X-Share-Password": "secret"}
    )
    assert resp.status_code == 200
    assert resp.json()["messages"][0]["id"] == message_id
    assert resp.headers["cache-control"] == "private, no-store"
    assert (
        public_client.get(
            f"/api/public/share/{token}/media/{media_id}"
        ).status_code
        == 200
    )
    payload = auth_client.get("/api/share").json()
    items = payload["items"]
    assert items[0]["view_count"] == 1
    assert items[0]["last_viewed_at"] is not None
    assert payload["summary"]["views"] == 1


def test_public_expired_invalid_and_revoked(
    auth_client: TestClient, public_client: TestClient
):
    message_id, _ = _message()

    expired = _create_share(auth_client, "message", message_id)
    with session_scope() as db:
        db.get(ShareLink, expired["token"]).expires_at = utcnow() - timedelta(seconds=1)
    assert public_client.get(f"/api/public/share/{expired['token']}").status_code == 404
    assert (
        public_client.get(f"/api/public/share/{expired['token']}/media/1").status_code
        == 404
    )

    assert public_client.get("/api/public/share/does-not-exist").status_code == 404

    revoked = _create_share(auth_client, "message", message_id)
    headers = _csrf_headers(auth_client)
    assert (
        auth_client.delete(f"/api/share/{revoked['token']}", headers=headers).json()
        == {"ok": True}
    )
    assert public_client.get(f"/api/public/share/{revoked['token']}").status_code == 404


def test_public_media_scope_and_thumb(
    auth_client: TestClient, public_client: TestClient, tmp_path
):
    folder = org_repo.create_folder("媒体夹")
    in_message, in_media = _message("in", with_media=True, tmp_path=tmp_path)
    out_message, out_media = _message("out", with_media=True, tmp_path=tmp_path)
    org_repo.add_messages_to_folder(folder["id"], [in_message])

    folder_share = _create_share(auth_client, "folder", folder["id"])
    base = f"/api/public/share/{folder_share['token']}/media"

    resp = public_client.get(f"{base}/{in_media}")
    assert resp.status_code == 200
    assert resp.content == b"image-bytes"

    resp = public_client.get(f"{base}/{in_media}?thumb=1")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/webp")
    assert resp.content == b"thumb-bytes"

    assert public_client.get(f"{base}/{out_media}").status_code == 404
    assert public_client.get(f"/api/public/share/bad-token/media/{in_media}").status_code == 404

    message_share = _create_share(auth_client, "message", in_message)
    assert (
        public_client.get(
            f"/api/public/share/{message_share['token']}/media/{in_media}"
        ).status_code
        == 200
    )
    assert (
        public_client.get(
            f"/api/public/share/{message_share['token']}/media/{out_media}"
        ).status_code
        == 404
    )


def test_auth_routes_require_login_and_csrf():
    get_settings_service().set_admin("admin", hash_password("password123"))
    get_settings_service().set_onboarded()

    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(router)
    client = TestClient(app)

    assert client.get("/api/share").status_code == 401
    csrf = client.cookies.get(CSRF_COOKIE_NAME)
    assert csrf

    client.cookies.set(COOKIE_NAME, create_session("admin"))
    assert client.get("/api/share").status_code == 200

    message_id, _ = _message()
    payload = {"scope_type": "message", "scope_id": message_id}
    assert client.post("/api/share", json=payload).status_code == 403
    assert (
        client.post(
            "/api/share", json=payload, headers={"X-CSRF-Token": csrf}
        ).status_code
        == 200
    )


def test_share_repo_validations_and_invalid_inputs():
    with pytest.raises(ValueError):
        share_repo.create_share("chat", 1)
    with pytest.raises(ValueError):
        share_repo.create_share("message", "1")
    with pytest.raises(ValueError):
        share_repo.create_share("message", 1, expires_in=0)
    with pytest.raises(LookupError):
        share_repo.create_share("message", 999999)
    with pytest.raises(LookupError):
        share_repo.create_share("folder", 999999)

    assert share_repo.resolve_share("missing") is None
    assert share_repo.resolve_share(None) is None
    assert share_repo.revoke_share("missing") is False
    assert share_repo.share_media("missing", 1) is None
    assert share_repo.share_media(None, 1) is None


def test_bulk_revoke_shares_api(auth_client: TestClient):
    message_id, _ = _message("批量分享")
    first = _create_share(auth_client, "message", message_id)
    second = _create_share(auth_client, "message", message_id)
    keep = _create_share(auth_client, "message", message_id)

    headers = _csrf_headers(auth_client)
    response = auth_client.post(
        "/api/share/bulk-revoke",
        json={"tokens": [first["token"], second["token"], first["token"]]},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "revoked": 2}
    remaining = auth_client.get("/api/share").json()["items"]
    assert [item["token"] for item in remaining] == [keep["token"]]

    headers = _csrf_headers(auth_client)
    assert (
        auth_client.post("/api/share/bulk-revoke", json={"tokens": []}, headers=headers).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/share/bulk-revoke", json={"tokens": ["", 1]}, headers=headers
        ).status_code
        == 400
    )


def test_deleting_folder_or_local_message_revokes_shares():
    from vaultpup.db import share_repo as repo
    from vaultpup.db.models import LocalThread, LocalThreadMessage
    from vaultpup.db.session import session_scope

    folder = org_repo.create_folder("待删除")
    folder_share = repo.create_share("folder", folder["id"])
    org_repo.delete_folder(folder["id"])
    with session_scope() as db:
        assert db.get(ShareLink, folder_share["token"]) is None

    with session_scope() as db:
        thread = LocalThread(title="分享清理")
        db.add(thread)
        db.flush()
        message = LocalThreadMessage(thread_id=thread.id, author="admin", text="hello")
        db.add(message)
        db.flush()
        message_id = message.id
    message_share = repo.create_share("local_message", message_id)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vaultpup.web.auth import require_user
    from vaultpup.web.local_routes import router as local_router

    app = FastAPI()
    app.include_router(local_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)
    assert client.delete(f"/api/local-messages/{message_id}").status_code == 200
    with session_scope() as db:
        assert db.get(ShareLink, message_share["token"]) is not None
    assert repo.resolve_share(message_share["token"]) is None
    assert client.post(f"/api/local-messages/{message_id}/restore").status_code == 200
    assert repo.resolve_share(message_share["token"]) is not None
    assert client.delete(f"/api/local-messages/{message_id}").status_code == 200
    assert client.delete(f"/api/local-messages/{message_id}/purge").status_code == 200
    with session_scope() as db:
        assert db.get(ShareLink, message_share["token"]) is None
