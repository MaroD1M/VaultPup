"""时区设置：数据库优先、非法值回退，以及 /api/me 初始化字段。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import optional_user
from vaultpup.web.auth_routes import router as auth_router


def test_get_timezone_uses_db_when_valid(monkeypatch):
    svc = get_settings_service()
    monkeypatch.setattr(svc._app, "tz", "Europe/Berlin")
    svc.set_plain("timezone", "Asia/Tokyo")

    assert svc.get_timezone() == "Asia/Tokyo"


def test_get_timezone_falls_back_to_app_timezone(monkeypatch):
    svc = get_settings_service()
    monkeypatch.setattr(svc._app, "tz", "Europe/Berlin")
    svc.set_plain("timezone", "")

    assert svc.get_timezone() == "Europe/Berlin"


def test_get_timezone_invalid_db_falls_back_to_app_timezone(monkeypatch):
    svc = get_settings_service()
    monkeypatch.setattr(svc._app, "tz", "Europe/Berlin")
    svc.set_plain("timezone", "Not/AZone")

    assert svc.get_timezone() == "Europe/Berlin"


def test_get_timezone_invalid_app_falls_back_to_utc(monkeypatch):
    svc = get_settings_service()
    monkeypatch.setattr(svc._app, "tz", "Not/AZone")
    svc.set_plain("timezone", "Also/Invalid")

    assert svc.get_timezone() == "UTC"


def test_me_includes_effective_timezone(monkeypatch):
    svc = get_settings_service()
    monkeypatch.setattr(svc._app, "tz", "Europe/Berlin")
    svc.set_plain("timezone", "Asia/Tokyo")

    app = FastAPI()
    app.include_router(auth_router)
    app.dependency_overrides[optional_user] = lambda: "tester"
    client = TestClient(app)

    body = client.get("/api/me").json()

    assert body["timezone"] == "Asia/Tokyo"
