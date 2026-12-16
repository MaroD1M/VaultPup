"""CSRF 双提交 Cookie 契约测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from vaultpup.settings import bootstrap
from vaultpup.settings.service import get_settings_service
from vaultpup.web.app import app
from vaultpup.web.auth import hash_password

PASSWORD = "password123"


def _onboard() -> None:
    svc = get_settings_service()
    svc.set_admin("admin", hash_password(PASSWORD))
    svc.set_onboarded()


def _login(client: TestClient) -> None:
    res = client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert res.status_code == 200


def test_setup_complete_exempt_from_csrf(monkeypatch):
    token = bootstrap.ensure_setup_token()

    async def fake_start_background() -> None:
        return None

    class FakeManager:
        async def restart(self) -> bool:
            return False

    monkeypatch.setattr("vaultpup.runtime.start_background", fake_start_background)
    monkeypatch.setattr("vaultpup.settings.botapi_manager.get_manager", lambda: FakeManager())

    client = TestClient(app)
    res = client.post(
        "/api/setup/complete",
        json={
            "token": token,
            "admin_username": "admin",
            "admin_password": PASSWORD,
        },
    )
    assert res.status_code == 200
    assert get_settings_service().is_onboarded()
    assert client.cookies.get("vaultpup_csrf")


def test_login_exempt_and_issues_csrf_cookie():
    _onboard()
    client = TestClient(app)

    res = client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert res.status_code == 200
    assert res.cookies.get("vaultpup_csrf")


def test_get_me_issues_csrf_cookie():
    _onboard()
    client = TestClient(app)

    res = client.get("/api/me")
    assert res.status_code == 200
    assert res.cookies.get("vaultpup_csrf")
    assert res.json()["mask_all_media"] is False


def test_settings_write_requires_csrf_header():
    _onboard()
    client = TestClient(app)
    _login(client)

    csrf = client.cookies.get("vaultpup_csrf")
    assert csrf

    res = client.put("/api/settings", json={"page_size": 20})
    assert res.status_code == 403
    assert res.json() == {"detail": "CSRF 校验失败"}

    res = client.put(
        "/api/settings",
        json={"page_size": 20},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 200
    assert res.json()["page_size"] == 20


def test_csrf_header_mismatch_rejected():
    _onboard()
    client = TestClient(app)
    _login(client)

    res = client.put(
        "/api/settings",
        json={"page_size": 10},
        headers={"X-CSRF-Token": "wrong-token"},
    )
    assert res.status_code == 403
    assert res.json() == {"detail": "CSRF 校验失败"}
