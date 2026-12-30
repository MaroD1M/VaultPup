"""本地会话收集链接：管理、公开只写提交、配额与安全边界。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from vaultpup.config import get_settings
from vaultpup.db.models import (
    CollectionLink,
    LocalThread,
    LocalThreadMessage,
    utcnow,
)
from vaultpup.db.session import session_scope
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import hash_password, require_user
from vaultpup.web.collection_routes import public_router, router
from vaultpup.web.csrf import CSRF_COOKIE_NAME, CSRFMiddleware
from vaultpup.web.local_routes import router as local_router


@pytest.fixture(autouse=True)
def _reset_limiter():
    from vaultpup.web import collection_routes

    collection_routes._collect_limiter.clear()
    yield
    collection_routes._collect_limiter.clear()


@pytest.fixture
def auth_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(router)
    app.include_router(local_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


@pytest.fixture
def public_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(public_router)
    return TestClient(app)


def _thread(title: str = "收集会话") -> int:
    with session_scope() as db:
        thread = LocalThread(title=title, created_at=utcnow(), updated_at=utcnow())
        db.add(thread)
        db.flush()
        return thread.id


def _csrf_headers(client: TestClient) -> dict[str, str]:
    assert client.get("/api/collections").status_code == 200
    token = client.cookies.get(CSRF_COOKIE_NAME)
    assert token
    return {"X-CSRF-Token": token}


def _create(client: TestClient, thread_id: int, **extra) -> dict:
    headers = _csrf_headers(client)
    payload = {"thread_id": thread_id, **extra}
    resp = client.post("/api/collections", json=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_collection_management_flow(auth_client: TestClient):
    thread_id = _thread("收集目标")
    created = _create(
        auth_client,
        thread_id,
        title="资料收集",
        hint="请上传文件",
        password="secret",
        expires_in=3600,
        max_submissions=2,
        max_total_mb=2,
        allow_nickname=True,
    )
    assert created["thread_id"] == thread_id
    assert created["thread_title"] == "收集目标"
    assert created["title"] == "资料收集"
    assert created["hint"] == "请上传文件"
    assert created["password_protected"] is True
    assert created["status"] == "active"
    assert created["max_submissions"] == 2
    assert created["max_total_mb"] == 2
    assert created["allow_nickname"] is True
    assert len(created["token"]) >= 40

    listing = auth_client.get("/api/collections", params={"thread_id": thread_id}).json()
    assert [item["token"] for item in listing["items"]] == [created["token"]]
    assert listing["summary"] == {"total": 1, "active": 1, "submissions": 0}

    headers = _csrf_headers(auth_client)
    assert (
        auth_client.post(
            "/api/collections",
            json={"thread_id": thread_id},
            headers=headers,
        ).status_code
        == 400
    )

    headers = _csrf_headers(auth_client)
    assert (
        auth_client.post(
            "/api/collections",
            json={"thread_id": 999999},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        auth_client.post(
            "/api/collections",
            json={"thread_id": thread_id, "password": "123"},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        auth_client.post(
            "/api/collections",
            json={"thread_id": thread_id, "max_submissions": -1},
            headers=headers,
        ).status_code
        == 400
    )

    paused = auth_client.patch(
        f"/api/collections/{created['token']}",
        json={"enabled": False},
        headers=headers,
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    resumed = auth_client.patch(
        f"/api/collections/{created['token']}",
        json={"enabled": True},
        headers=headers,
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert (
        auth_client.patch(
            f"/api/collections/{created['token']}",
            json={"enabled": "yes"},
            headers=headers,
        ).status_code
        == 400
    )

    assert auth_client.delete(f"/api/collections/{created['token']}", headers=headers).json() == {
        "ok": True
    }
    assert (
        auth_client.delete(f"/api/collections/{created['token']}", headers=headers).status_code
        == 404
    )


def test_public_collection_meta_password_and_submissions(
    auth_client: TestClient, public_client: TestClient
):
    thread_id = _thread("访客收集")
    created = _create(
        auth_client,
        thread_id,
        title="提交入口",
        hint="文字或附件",
        password="secret",
        max_submissions=2,
    )
    token = created["token"]

    assert public_client.get(f"/api/public/collect/{token}").status_code == 401
    wrong = public_client.get(
        f"/api/public/collect/{token}", headers={"X-Collect-Password": "wrong"}
    )
    assert wrong.status_code == 401
    meta_resp = public_client.get(
        f"/api/public/collect/{token}", headers={"X-Collect-Password": "secret"}
    )
    assert meta_resp.status_code == 200
    meta = meta_resp.json()
    assert meta["title"] == "提交入口"
    assert meta["hint"] == "文字或附件"
    assert meta["password_protected"] is True
    assert meta["allow_nickname"] is True
    assert meta["max_files"] >= 1
    assert meta["remaining_submissions"] == 2
    assert meta["remaining_bytes"] == 1024 * 1024 * 1024
    assert "thread_id" not in meta
    assert "token" not in meta

    no_password = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "hi"},
    )
    assert no_password.status_code == 401

    headers = {"X-Collect-Password": "secret"}
    submitted = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "hello", "nickname": "访客A"},
        files=[("files", ("a.txt", b"hello", "text/plain"))],
        headers=headers,
    )
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["ok"] is True
    assert "id" not in body
    assert "attachments" not in body

    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .where(LocalThreadMessage.thread_id == thread_id)
            .order_by(LocalThreadMessage.id)
        ).one()
        message_id = message.id
        assert message.thread_id == thread_id
        assert message.origin == "collection"
        assert message.collection_token == token
        assert message.author == "访客A"
        assert message.text == "hello"
        assert len(message.attachments) == 1
        attachment = message.attachments[0]
        assert attachment.file_name == "a.txt"
        assert attachment.size_bytes == 5
        assert Path(attachment.storage_path).is_file()
        assert Path(attachment.storage_path).is_relative_to(
            get_settings().data_dir / "local" / "threads"
        )
        link = db.get(CollectionLink, token)
        assert link.submission_count == 1
        assert link.submitted_bytes == 5
        assert link.last_submitted_at is not None

    remaining_meta = public_client.get(f"/api/public/collect/{token}", headers=headers).json()
    assert remaining_meta["remaining_submissions"] == 1
    assert remaining_meta["remaining_bytes"] == 1024 * 1024 * 1024 - 5

    second = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "second"},
        headers=headers,
    )
    assert second.status_code == 200
    assert "id" not in second.json()
    with session_scope() as db:
        messages = list(
            db.scalars(
                select(LocalThreadMessage)
                .where(LocalThreadMessage.thread_id == thread_id)
                .order_by(LocalThreadMessage.id)
            )
        )
        message = messages[-1]
        assert message.id != message_id
        assert message.author is None
        assert message.origin == "collection"

    assert public_client.get(f"/api/public/collect/{token}", headers=headers).status_code == 410
    assert (
        public_client.post(
            f"/api/public/collect/{token}", data={"text": "third"}, headers=headers
        ).status_code
        == 410
    )

    headers_csrf = _csrf_headers(auth_client)
    assert auth_client.delete(f"/api/collections/{token}", headers=headers_csrf).status_code == 200
    with session_scope() as db:
        assert db.get(CollectionLink, token) is None
        assert (
            db.scalars(
                select(LocalThreadMessage).where(
                    LocalThreadMessage.thread_id == thread_id,
                    LocalThreadMessage.text == "second",
                )
            ).one()
            is not None
        )


def test_collection_quota_file_cleanup_and_nickname_switch(
    auth_client: TestClient, public_client: TestClient
):
    thread_id = _thread("容量收集")
    created = _create(
        auth_client,
        thread_id,
        max_total_mb=1,
        max_submissions=10,
        allow_nickname=False,
    )
    token = created["token"]
    first = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "first", "nickname": "忽略昵称"},
        files=[("files", ("big.bin", b"a" * 600_000, "application/octet-stream"))],
    )
    assert first.status_code == 200, first.text
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage).where(LocalThreadMessage.thread_id == thread_id)
        ).one()
        assert message.origin == "collection"
        assert message.author is None
        stored_files = list(
            (get_settings().data_dir / "local" / "threads" / str(thread_id)).iterdir()
        )
        assert len(stored_files) == 1

    too_large = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "second"},
        files=[("files", ("big2.bin", b"b" * 600_000, "application/octet-stream"))],
    )
    assert too_large.status_code == 413
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        assert link.submission_count == 1
        assert link.submitted_bytes == 600_000
        rows = list(db.query(LocalThreadMessage).filter(LocalThreadMessage.thread_id == thread_id))
        assert len(rows) == 1
    stored_files = list((get_settings().data_dir / "local" / "threads" / str(thread_id)).iterdir())
    assert len(stored_files) == 1


def test_collection_unavailable_and_thread_delete(
    auth_client: TestClient, public_client: TestClient
):
    thread_id = _thread("待删除")
    created = _create(auth_client, thread_id)
    token = created["token"]
    assert public_client.get(f"/api/public/collect/{token}").status_code == 200

    with session_scope() as db:
        link = db.get(CollectionLink, token)
        link.expires_at = utcnow().replace(year=2000)
    assert public_client.get(f"/api/public/collect/{token}").status_code == 404

    headers = _csrf_headers(auth_client)
    resp = auth_client.patch(f"/api/collections/{token}", json={"enabled": True}, headers=headers)
    assert resp.status_code == 200
    with session_scope() as db:
        db.get(CollectionLink, token).expires_at = None
    assert public_client.get(f"/api/public/collect/{token}").status_code == 200

    # 删除线程移入回收站：收集链接暂时不可用，恢复后恢复，永久删除才清理链接。
    assert auth_client.delete(f"/api/local-threads/{thread_id}", headers=headers).status_code == 200
    assert public_client.get(f"/api/public/collect/{token}").status_code == 404
    with session_scope() as db:
        assert db.get(CollectionLink, token) is not None
    assert auth_client.post(f"/api/local-threads/{thread_id}/restore", headers=headers).status_code == 200
    assert public_client.get(f"/api/public/collect/{token}").status_code == 200
    assert auth_client.delete(f"/api/local-threads/{thread_id}", headers=headers).status_code == 200
    assert auth_client.delete(f"/api/local-threads/{thread_id}/purge", headers=headers).status_code == 200
    with session_scope() as db:
        assert db.get(CollectionLink, token) is None


def test_collection_message_identity_serialization_and_quota_rollback(
    auth_client: TestClient, public_client: TestClient
):
    thread_id = _thread("身份与回退")
    created = _create(auth_client, thread_id)
    token = created["token"]
    resp = public_client.post(
        f"/api/public/collect/{token}",
        data={"text": "visitor item", "nickname": "访客A"},
        files=[("files", ("note.txt", b"1234567890", "text/plain"))],
    )
    assert resp.status_code == 200

    messages = auth_client.get(f"/api/local-threads/{thread_id}/messages").json()["items"]
    assert len(messages) == 1
    message = messages[0]
    assert message["origin"] == "collection"
    assert message["author"] == "访客A"
    assert message["author_display_name"] == "访客A"
    assert message["author_user_id"] is None
    assert message["author_avatar_url"] is None

    with session_scope() as db:
        link = db.get(CollectionLink, token)
        assert link.submission_count == 1
        assert link.submitted_bytes == 10

    headers = _csrf_headers(auth_client)
    assert (
        auth_client.delete(f"/api/local-messages/{message['id']}", headers=headers).status_code
        == 200
    )
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        assert link.submission_count == 0
        assert link.submitted_bytes == 0
    meta = public_client.get(f"/api/public/collect/{token}").json()
    assert meta["remaining_submissions"] == 200
    assert meta["remaining_bytes"] == 1024 * 1024 * 1024

    # 从回收站恢复后配额回退到已提交状态。
    assert auth_client.post(f"/api/local-messages/{message['id']}/restore", headers=headers).status_code == 200
    with session_scope() as db:
        link = db.get(CollectionLink, token)
        assert link.submission_count == 1
        assert link.submitted_bytes == 10


def test_collection_bulk_delete_and_auth_csrf(auth_client: TestClient):
    thread_id = _thread("批量收集")
    other_thread_id = _thread("批量收集二")
    first = _create(auth_client, thread_id)
    second = _create(auth_client, other_thread_id)
    headers = _csrf_headers(auth_client)
    resp = auth_client.post(
        "/api/collections/bulk-delete",
        json={"tokens": [first["token"], second["token"], first["token"]]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "deleted": 2}

    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    no_csrf = TestClient(app)
    assert no_csrf.post("/api/collections", json={"thread_id": thread_id}).status_code == 403


def test_collection_management_requires_login():
    get_settings_service().set_admin("admin", hash_password("password123"))
    get_settings_service().set_onboarded()
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/api/collections").status_code == 401
    assert client.post("/api/collections", json={"thread_id": 1}).status_code == 401


def test_collection_submit_survives_audit_failure(
    auth_client: TestClient, public_client: TestClient, monkeypatch
):
    thread_id = _thread("审计容错")
    created = _create(auth_client, thread_id)
    token = created["token"]
    from vaultpup.web import collection_routes

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(collection_routes.pending_mod, "audit", fail_audit)
    resp = public_client.post(f"/api/public/collect/{token}", data={"text": "still works"})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage).where(LocalThreadMessage.thread_id == thread_id)
        ).one()
        assert message.text == "still works"
        assert db.get(CollectionLink, token).submission_count == 1
