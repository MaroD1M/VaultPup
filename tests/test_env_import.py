"""环境变量一次性导入语义测试。"""

from __future__ import annotations

from vaultpup.config import get_settings
from vaultpup.settings import bootstrap
from vaultpup.settings import service as service_mod
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import verify_password


def _apply_env(monkeypatch, **values: str) -> None:
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    service_mod.get_settings_service.cache_clear()


def test_complete_env_import_onboards_and_removes_setup_token(monkeypatch):
    _apply_env(
        monkeypatch,
        VAULTPUP_BOT_TOKEN="123456:bot-token",
        VAULTPUP_API_ID="654321",
        VAULTPUP_API_HASH="api-hash",
        VAULTPUP_WEB_USERNAME="owner",
        VAULTPUP_WEB_PASSWORD="password123",
        VAULTPUP_ACCESS_MODE="allowlist",
        VAULTPUP_LANGUAGE="en",
        VAULTPUP_ADMIN_TG_ID="777",
    )
    token_path = get_settings().data_dir / "SETUP_TOKEN"
    assert bootstrap.ensure_setup_token()
    assert token_path.exists()

    assert bootstrap.import_env_if_possible() is True

    svc = get_settings_service()
    assert svc.is_onboarded()
    username, password_hash = svc.get_admin()
    assert username == "owner"
    assert verify_password("password123", password_hash) is True
    assert verify_password("wrong-password", password_hash) is False
    assert svc.get_secret("bot_token") == "123456:bot-token"
    assert svc.get_secret("api_id") == "654321"
    assert svc.get_secret("api_hash") == "api-hash"
    assert svc.get_access_mode() == "allowlist"
    assert svc.get_language() == "en"
    assert svc.get_admin_tg_id() == 777
    assert not token_path.exists()

    # 幂等：已引导后再次调用不覆盖、不重复导入。
    assert bootstrap.import_env_if_possible() is False


def test_partial_env_falls_back_to_setup(monkeypatch):
    _apply_env(
        monkeypatch,
        VAULTPUP_BOT_TOKEN="123456:bot-token",
        VAULTPUP_WEB_PASSWORD="password123",
    )

    assert bootstrap.import_env_if_possible() is False

    svc = get_settings_service()
    assert not svc.is_onboarded()
    assert svc.get_admin() == (None, None)
    assert svc.get_secret("bot_token") is None
    assert bootstrap.ensure_setup_token()


def test_already_onboarded_env_import_does_not_overwrite(monkeypatch):
    svc = get_settings_service()
    svc.set_admin("existing", "scrypt$old$hash")
    svc.set_secret("bot_token", "existing-token")
    svc.set_onboarded()

    _apply_env(
        monkeypatch,
        VAULTPUP_BOT_TOKEN="new-token",
        VAULTPUP_API_ID="1",
        VAULTPUP_API_HASH="new-hash",
        VAULTPUP_WEB_USERNAME="new-admin",
        VAULTPUP_WEB_PASSWORD="password123",
    )

    assert bootstrap.import_env_if_possible() is False
    assert svc.get_admin() == ("existing", "scrypt$old$hash")
    assert svc.get_secret("bot_token") == "existing-token"
    assert svc.get_secret("api_hash") is None
