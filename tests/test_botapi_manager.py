"""Local Bot API 启动诊断：stderr 落盘、退出原因与凭据空白处理。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from vaultpup.settings import botapi_manager
from vaultpup.settings.service import get_settings_service


def _script(path: Path, api_hash: str) -> Path:
    path.write_text(
        "#!/bin/sh\n"
        "echo 'FATAL: Invalid api_id/api_hash' >&2\n"
        f"echo 'api_hash={api_hash}' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def test_bot_api_stderr_is_logged_and_redacted(tmp_path, monkeypatch):
    secret = "a" * 32
    exe = _script(tmp_path / "telegram-bot-api", secret)
    monkeypatch.setattr(
        botapi_manager.shutil,
        "which",
        lambda name: str(exe) if name == botapi_manager.BIN else None,
    )
    svc = get_settings_service()
    svc.set_secret("api_id", "12345")
    svc.set_secret("api_hash", secret)

    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is True
        watch = manager._watch_task
        assert watch is not None
        await asyncio.wait_for(watch, timeout=5)
        await manager.stop()

    asyncio.run(run())

    assert manager.is_running() is False
    assert manager.log_path.is_file()
    log_text = manager.log_path.read_text(encoding="utf-8")
    assert "Invalid api_id/api_hash" in log_text
    error = manager.last_error()
    assert error is not None
    assert "Telegram API ID/Hash 无效" in error
    assert secret not in error


def test_botapi_uses_supported_http_ip_option(tmp_path, monkeypatch):
    secret = "a" * 32
    args_file = tmp_path / "args.txt"
    exe = tmp_path / "telegram-bot-api"
    exe.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$@\" > {args_file}\n"
        "echo 'FATAL: Invalid api_id/api_hash' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setattr(
        botapi_manager.shutil,
        "which",
        lambda name: str(exe) if name == botapi_manager.BIN else None,
    )
    svc = get_settings_service()
    svc.set_secret("api_id", "12345")
    svc.set_secret("api_hash", secret)
    manager = botapi_manager.BotApiManager()

    async def run() -> None:
        assert await manager.start() is True
        watch = manager._watch_task
        assert watch is not None
        await asyncio.wait_for(watch, timeout=5)
        await manager.stop()

    asyncio.run(run())
    args = args_file.read_text(encoding="utf-8")
    assert "--http-ip-address=127.0.0.1" in args
    assert "--http-address=127.0.0.1" not in args


def test_invalid_api_hash_format_is_rejected(monkeypatch):
    svc = get_settings_service()
    svc.set_secret("api_id", "12345")
    svc.set_secret("api_hash", "not-a-valid-hash")

    manager = botapi_manager.BotApiManager()

    assert asyncio.run(manager.start()) is False
    error = manager.last_error()
    assert error is not None
    assert "32 位十六进制" in error


def test_bot_credentials_strip_whitespace():
    svc = get_settings_service()
    svc.set_secret("bot_token", " 123:abc \n")
    svc.set_secret("api_id", " 12345 ")
    svc.set_secret("api_hash", " hash-value ")

    creds = svc.get_bot_credentials()

    assert creds == {
        "bot_token": "123:abc",
        "api_id": 12345,
        "api_hash": "hash-value",
    }
