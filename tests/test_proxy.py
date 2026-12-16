"""应用内代理：URL 解析、proxychains 命令与缺失依赖处理。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from vaultpup.settings import proxy as proxy_mod
from vaultpup.settings.botapi_manager import BotApiManager
from vaultpup.settings.proxy import (
    ProxyError,
    parse_proxy_url,
    render_proxychains,
    wrap_botapi_command,
)
from vaultpup.settings.service import get_settings_service


def test_parse_socks5_with_auth_and_defaults():
    cfg = parse_proxy_url("socks5://alice:secret@proxy.example:1080")
    assert (cfg.scheme, cfg.host, cfg.port) == ("socks5", "proxy.example", 1080)
    assert cfg.username == "alice" and cfg.password == "secret"
    http = parse_proxy_url("http://proxy.example")
    assert (http.scheme, http.port) == ("http", 8080)


def test_parse_rejects_invalid():
    with pytest.raises(ProxyError):
        parse_proxy_url("ftp://x:1")
    with pytest.raises(ProxyError):
        parse_proxy_url("socks5://:1080")
    with pytest.raises(ProxyError):
        parse_proxy_url("socks5://user:pw@host:99999")
    with pytest.raises(ProxyError):
        parse_proxy_url("socks5://bad host:1080")


def test_render_proxychains_contains_proxy_list():
    cfg = parse_proxy_url("socks5h://u:p@127.0.0.1:1080")
    text = render_proxychains(cfg)
    assert "strict_chain" in text and "proxy_dns" in text
    assert "socks5 127.0.0.1 1080 u p" in text


def test_wrap_command_without_proxy():
    cmd = wrap_botapi_command("/usr/bin/telegram-bot-api", ["--local"], None, Path("/tmp/x"))
    assert cmd == ["/usr/bin/telegram-bot-api", "--local"]


def test_wrap_command_with_proxy(tmp_path, monkeypatch):
    monkeypatch.setattr(proxy_mod, "proxychains_binary", lambda: "/usr/bin/proxychains4")
    conf = tmp_path / "proxychains.conf"
    cmd = wrap_botapi_command(
        "/usr/bin/telegram-bot-api",
        ["--local"],
        "socks5://u:p@127.0.0.1:1080",
        conf,
    )
    assert cmd[:4] == ["/usr/bin/proxychains4", "-q", "-f", str(conf)]
    assert cmd[4:] == ["/usr/bin/telegram-bot-api", "--local"]
    assert "socks5 127.0.0.1 1080 u p" in conf.read_text()


def test_wrap_command_missing_proxychains(monkeypatch):
    monkeypatch.setattr(proxy_mod, "proxychains_binary", lambda: None)
    with pytest.raises(ProxyError):
        wrap_botapi_command(
            "/usr/bin/telegram-bot-api", ["--local"], "socks5://127.0.0.1:1080", Path("/tmp/x")
        )


def test_manager_refuses_to_start_without_proxychains(monkeypatch):
    svc = get_settings_service()
    svc.set_secret("api_id", "1")
    svc.set_secret("api_hash", "h")
    svc.set_secret("proxy_url", "socks5://127.0.0.1:1080")

    monkeypatch.setattr("vaultpup.settings.botapi_manager.shutil.which", lambda name: "/usr/bin/telegram-bot-api")
    monkeypatch.setattr(proxy_mod, "proxychains_binary", lambda: None)

    manager = BotApiManager()
    assert asyncio.run(manager.start()) is False
    assert manager.is_running() is False


def test_masked_settings_hides_proxy_url():
    svc = get_settings_service()
    svc.set_secret("proxy_url", "socks5://user:pass@host:1080")
    masked = svc.masked_settings()
    assert masked["proxy_url"] == "***"
    assert masked["proxy_display"] == "socks5://host:1080"
    svc.delete_secret("proxy_url")
    assert svc.masked_settings()["proxy_url"] is None
    assert svc.masked_settings()["proxy_display"] is None
