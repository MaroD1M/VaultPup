"""账户资料、密码与头像 API。"""

from __future__ import annotations

import io

from fastapi.testclient import TestClient
from PIL import Image

from vaultpup.db import users
from vaultpup.settings.service import get_settings_service
from vaultpup.web.app import app
from vaultpup.web.auth import hash_password

PASSWORD = "password123"


def _client() -> TestClient:
    svc = get_settings_service()
    svc.set_admin("admin", hash_password(PASSWORD))
    svc.set_onboarded()
    client = TestClient(app)
    res = client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert res.status_code == 200, res.text
    return client


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("vaultpup_csrf") or ""}


def test_me_returns_profile_fields():
    client = _client()
    data = client.get("/api/me").json()
    assert data["username"] == "admin"
    assert data["display_name"] == "admin"
    assert data["is_admin"] is True
    assert data["avatar_url"] is None
    assert data["id"] > 0


def test_display_name_can_change_without_password():
    client = _client()
    res = client.patch(
        "/api/me/profile",
        json={"display_name": "Archivist"},
        headers=_csrf(client),
    )
    assert res.status_code == 200, res.text
    assert res.json()["display_name"] == "Archivist"
    assert users.get_primary().display_name == "Archivist"
    # 仅改显示名不应让当前会话失效。
    assert client.get("/api/settings").status_code == 200


def test_username_change_requires_password_and_reissues_session():
    client = _client()
    bad = client.patch(
        "/api/me/profile",
        json={"username": "owner", "current_password": "wrong-password"},
        headers=_csrf(client),
    )
    assert bad.status_code == 400
    ok = client.patch(
        "/api/me/profile",
        json={"username": "owner", "current_password": PASSWORD},
        headers=_csrf(client),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["username"] == "owner"
    assert client.get("/api/settings").status_code == 200
    client.cookies.clear()
    assert (
        client.post("/api/login", json={"username": "admin", "password": PASSWORD}).status_code
        == 401
    )
    assert (
        client.post("/api/login", json={"username": "owner", "password": PASSWORD}).status_code
        == 200
    )


def test_password_change_invalidates_other_sessions():
    first = _client()
    second = TestClient(app)
    assert second.post("/api/login", json={"username": "admin", "password": PASSWORD}).status_code == 200
    assert second.get("/api/settings").status_code == 200

    changed = first.post(
        "/api/me/password",
        json={
            "current_password": PASSWORD,
            "new_password": "new-password-456",
            "confirm_password": "new-password-456",
        },
        headers=_csrf(first),
    )
    assert changed.status_code == 200, changed.text
    assert first.get("/api/settings").status_code == 200
    assert second.get("/api/settings").status_code == 401

    second.cookies.clear()
    assert (
        second.post(
            "/api/login",
            json={"username": "admin", "password": "new-password-456"},
        ).status_code
        == 200
    )


def test_password_change_rejects_mismatch_and_same_password():
    client = _client()
    mismatch = client.post(
        "/api/me/password",
        json={
            "current_password": PASSWORD,
            "new_password": "new-password-456",
            "confirm_password": "different-456",
        },
        headers=_csrf(client),
    )
    assert mismatch.status_code == 400
    same = client.post(
        "/api/me/password",
        json={
            "current_password": PASSWORD,
            "new_password": PASSWORD,
            "confirm_password": PASSWORD,
        },
        headers=_csrf(client),
    )
    assert same.status_code == 400


def _png() -> bytes:
    image = Image.new("RGBA", (96, 64), (220, 130, 60, 255))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def test_avatar_upload_and_delete():
    client = _client()
    res = client.put(
        "/api/me/avatar",
        files={"file": ("avatar.png", _png(), "image/png")},
        headers=_csrf(client),
    )
    assert res.status_code == 200, res.text
    url = res.json()["avatar_url"]
    assert url and url.startswith("/api/me/avatar?v=")
    image = client.get(url)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/webp"
    assert image.content[:4] == b"RIFF"

    removed = client.delete("/api/me/avatar", headers=_csrf(client))
    assert removed.status_code == 200
    assert removed.json()["avatar_url"] is None
    assert client.get("/api/me/avatar").status_code == 404


def test_avatar_rejects_invalid_image():
    client = _client()
    res = client.put(
        "/api/me/avatar",
        files={"file": ("avatar.txt", b"not an image", "text/plain")},
        headers=_csrf(client),
    )
    assert res.status_code == 400
