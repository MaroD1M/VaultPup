"""Local Bot API 失败时回退官方 Bot API：开关、模式切换与状态提示。"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

from vaultpup.ingest import bot_ingest
from vaultpup.settings import botapi_manager
from vaultpup.settings.service import get_settings_service
from vaultpup.web import settings_routes


def _configure_local_credentials() -> None:
    svc = get_settings_service()
    svc.set_secret("bot_token", "123:abc")
    svc.set_secret("api_id", "12345")
    svc.set_secret("api_hash", "a" * 32)


def _fallback_script(path: Path, api_hash: str) -> Path:
    path.write_text(
        "#!/bin/sh\n"
        "echo 'FATAL: Invalid api_id/api_hash' >&2\n"
        f"echo 'api_hash={api_hash}' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def _use_binary(monkeypatch, path: Path | None) -> None:
    monkeypatch.setattr(
        botapi_manager.shutil,
        "which",
        lambda name: str(path) if path is not None and name == botapi_manager.BIN else None,
    )


def test_fallback_setting_defaults_to_false_and_normalizes():
    svc = get_settings_service()

    assert svc.get_allow_official_fallback() is False
    assert svc.masked_settings()["allow_official_fallback"] is False
    assert svc.export_plain()["allow_official_fallback"] is False

    svc.set_allow_official_fallback(" TRUE ")
    assert svc.get_allow_official_fallback() is True
    assert svc.masked_settings()["allow_official_fallback"] is True

    result = svc.import_plain({"allow_official_fallback": "0"})
    assert result["applied"] == ["allow_official_fallback"]
    assert svc.get_allow_official_fallback() is False


def test_start_failure_uses_official_fallback_when_enabled(monkeypatch):
    _configure_local_credentials()
    get_settings_service().set_allow_official_fallback(True)
    _use_binary(monkeypatch, None)
    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is False
        assert manager.is_official_fallback() is True
        assert manager.mode() == botapi_manager.MODE_OFFICIAL_FALLBACK
        assert manager.active_api_base() == botapi_manager.OFFICIAL_API_BASE
        assert manager.fallback_available() is True
        error = manager.last_error()
        assert error is not None and "缺少 telegram-bot-api" in error
        await manager.stop()

    asyncio.run(run())


def test_local_exit_uses_official_fallback_when_enabled(tmp_path, monkeypatch):
    secret = "a" * 32
    _configure_local_credentials()
    get_settings_service().set_secret("api_hash", secret)
    get_settings_service().set_allow_official_fallback(True)
    exe = _fallback_script(tmp_path / "telegram-bot-api", secret)
    _use_binary(monkeypatch, exe)
    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is True
        watch = manager._watch_task
        assert watch is not None
        await asyncio.wait_for(watch, timeout=5)
        assert manager.is_official_fallback() is True
        assert manager.mode() == botapi_manager.MODE_OFFICIAL_FALLBACK
        assert manager.active_api_base() == botapi_manager.OFFICIAL_API_BASE
        await manager.stop()

    asyncio.run(run())


def test_enabled_but_no_token_keeps_clear_error(monkeypatch):
    svc = get_settings_service()
    svc.set_allow_official_fallback(True)
    svc.set_secret("api_id", "12345")
    svc.set_secret("api_hash", "a" * 32)
    _use_binary(monkeypatch, None)
    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is False
        assert manager.is_official_fallback() is False
        assert manager.mode() == botapi_manager.MODE_STOPPED
        error = manager.last_error()
        assert error is not None
        assert "无法回退官方 Bot API" in error
        assert "缺少 Bot Token" in error
        await manager.stop()

    asyncio.run(run())


def test_disabled_keeps_local_error_without_fallback(monkeypatch):
    _configure_local_credentials()
    _use_binary(monkeypatch, None)
    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is False
        assert manager.is_official_fallback() is False
        assert manager.mode() == botapi_manager.MODE_STOPPED
        assert manager.active_api_base() == manager._app.bot_api_base
        await manager.stop()

    asyncio.run(run())


def test_recovery_automatically_switches_back_to_local(tmp_path, monkeypatch):
    _configure_local_credentials()
    get_settings_service().set_allow_official_fallback(True)
    flag = tmp_path / "recover"
    exe = tmp_path / "telegram-bot-api"
    exe.write_text(
        "#!/bin/sh\n"
        f'if [ -f "{flag}" ]; then\n'
        "  sleep 30\n"
        "else\n"
        f'  : > "{flag}"\n'
        "  echo 'connection refused' >&2\n"
        "  exit 1\n"
        "fi\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    _use_binary(monkeypatch, exe)
    manager = botapi_manager.BotApiManager()
    manager._recovery_delay = 0.05

    async def run() -> None:
        assert await manager.start() is True
        watch = manager._watch_task
        assert watch is not None
        await asyncio.wait_for(watch, timeout=5)
        assert manager.is_official_fallback() is True

        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5
        while loop.time() < deadline:
            if manager.is_running() and not manager.is_official_fallback():
                break
            await asyncio.sleep(0.02)

        assert manager.is_running() is True
        assert manager.is_official_fallback() is False
        assert manager.mode() == botapi_manager.MODE_LOCAL
        assert manager.active_api_base() == manager._app.bot_api_base
        await manager.stop()

    asyncio.run(run())


class _FakeSession:
    def __init__(self, api) -> None:
        self.api = api
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _FakeBot:
    def __init__(self, token: str, session: _FakeSession) -> None:
        self.token = token
        self.session = session


def _install_fake_aiogram(monkeypatch, captured: list[tuple[str, bool]]) -> None:
    aiogram = types.ModuleType("aiogram")
    aiogram.Bot = _FakeBot  # type: ignore[attr-defined]

    client = types.ModuleType("aiogram.client")
    session_pkg = types.ModuleType("aiogram.client.session")
    aiohttp = types.ModuleType("aiogram.client.session.aiohttp")
    telegram = types.ModuleType("aiogram.client.telegram")

    class FakeAiohttpSession(_FakeSession):
        def __init__(self, api) -> None:
            super().__init__(api)

    class FakeTelegramAPIServer:
        @staticmethod
        def from_base(base: str, is_local: bool = False):
            captured.append((base, is_local))
            return {"base": base, "is_local": is_local}

    aiohttp.AiohttpSession = FakeAiohttpSession  # type: ignore[attr-defined]
    telegram.TelegramAPIServer = FakeTelegramAPIServer  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "aiogram", aiogram)
    monkeypatch.setitem(sys.modules, "aiogram.client", client)
    monkeypatch.setitem(sys.modules, "aiogram.client.session", session_pkg)
    monkeypatch.setitem(sys.modules, "aiogram.client.session.aiohttp", aiohttp)
    monkeypatch.setitem(sys.modules, "aiogram.client.telegram", telegram)


class _FakeManager:
    def __init__(self, *, fallback: bool, base: str) -> None:
        self._fallback = fallback
        self._base = base
        self.binary = None
        self.log_path = Path("/tmp/bot-api.log")

    def is_running(self) -> bool:
        return False

    def is_official_fallback(self) -> bool:
        return self._fallback

    def mode(self) -> str:
        return (
            botapi_manager.MODE_OFFICIAL_FALLBACK
            if self._fallback
            else botapi_manager.MODE_STOPPED
        )

    def active_api_base(self) -> str:
        return self._base

    def fallback_available(self) -> bool:
        return True

    def last_error(self) -> str | None:
        return "local bot-api failed"


def test_get_bot_rebuilds_for_official_fallback_and_back(monkeypatch):
    _configure_local_credentials()
    captured: list[tuple[str, bool]] = []
    _install_fake_aiogram(monkeypatch, captured)
    manager = _FakeManager(fallback=True, base=botapi_manager.OFFICIAL_API_BASE)
    monkeypatch.setattr(botapi_manager, "get_manager", lambda: manager)

    async def run() -> None:
        await bot_ingest.close_bot()
        bot = await bot_ingest.get_bot()
        assert bot is not None
        assert bot_ingest._bot_api_base == botapi_manager.OFFICIAL_API_BASE

        manager._fallback = False
        manager._base = "http://127.0.0.1:8081"
        bot2 = await bot_ingest.get_bot()
        assert bot2 is not None and bot2 is not bot
        assert bot_ingest._bot_api_base == "http://127.0.0.1:8081"
        await bot_ingest.close_bot()

    asyncio.run(run())

    assert captured == [
        (botapi_manager.OFFICIAL_API_BASE, False),
        ("http://127.0.0.1:8081", True),
    ]


def test_connection_api_reports_official_fallback_and_20mb_limit(monkeypatch):
    _configure_local_credentials()
    manager = _FakeManager(fallback=True, base=botapi_manager.OFFICIAL_API_BASE)
    monkeypatch.setattr(settings_routes, "get_manager", lambda: manager)

    class FakeBot:
        async def get_me(self):
            return types.SimpleNamespace(username="demo_bot")

    async def fake_get_bot():
        return FakeBot()

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)

    body = asyncio.run(settings_routes.test_connection())

    assert body["mode"] == botapi_manager.MODE_OFFICIAL_FALLBACK
    assert body["official_fallback"] is True
    assert body["api_base"] == botapi_manager.OFFICIAL_API_BASE
    assert body["download_limit_mb"] == 20
    assert "20MB" in body["download_limit_note"]
    assert body["telegram_ok"] is True
    assert body["bot_username"] == "demo_bot"
