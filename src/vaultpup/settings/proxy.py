"""应用内代理支持：把 Bot API 子进程包裹在 proxychains 中。

标准 telegram-bot-api 的 ``--proxy`` 仅影响 webhook，不影响 TDLib 到 Telegram
的连接；因此这里用 proxychains 的 LD_PRELOAD 方式拦截 bot-api 的 TCP 连接。
仅 bot-api 的 Telegram 出站走代理，应用与 127.0.0.1 的本地通信保持直连。
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

SUPPORTED_SCHEMES = {"socks4", "socks5", "socks5h", "http", "https"}
_DEFAULT_PORTS = {"socks4": 1080, "socks5": 1080, "socks5h": 1080, "http": 8080, "https": 8080}


class ProxyError(ValueError):
    """代理 URL 或 proxychains 环境不可用。"""


@dataclass(slots=True)
class ProxyConfig:
    scheme: str
    host: str
    port: int
    username: str | None = None
    password: str | None = None


def _safe(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value or any(ch.isspace() or ch in "\r\n\x00" for ch in value):
        raise ProxyError("代理主机/凭据不能包含空白或控制字符")
    return value


def parse_proxy_url(url: str) -> ProxyConfig:
    raw = (url or "").strip()
    if not raw:
        raise ProxyError("代理 URL 为空")
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in SUPPORTED_SCHEMES:
        raise ProxyError("仅支持 socks4/socks5/socks5h/http/https 代理")
    if not parsed.hostname:
        raise ProxyError("代理 URL 缺少主机")
    host = _safe(parsed.hostname)
    assert host is not None
    try:
        port = parsed.port or _DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise ProxyError("代理端口非法") from exc
    if not (1 <= port <= 65535):
        raise ProxyError("代理端口超出范围")
    username = _safe(unquote(parsed.username)) if parsed.username else None
    password = _safe(unquote(parsed.password)) if parsed.password else None
    if username and not password:
        raise ProxyError("代理用户名需要同时提供密码")
    normalized = "socks5" if scheme == "socks5h" else ("http" if scheme == "https" else scheme)
    return ProxyConfig(normalized, host, port, username, password)


def render_proxychains(config: ProxyConfig) -> str:
    proxy_line = f"{config.scheme} {config.host} {config.port}"
    if config.username:
        proxy_line += f" {config.username} {config.password}"
    return "\n".join(
        [
            "strict_chain",
            "proxy_dns",
            "tcp_read_time_out 15000",
            "tcp_connect_time_out 8000",
            "[ProxyList]",
            proxy_line,
            "",
        ]
    )


def write_proxychains_config(config: ProxyConfig, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render_proxychains(config), encoding="utf-8")
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    return dest


def proxychains_binary() -> str | None:
    return shutil.which("proxychains4") or shutil.which("proxychains")


def wrap_botapi_command(
    botapi_binary: str,
    botapi_args: list[str],
    proxy_url: str | None,
    config_path: Path,
) -> list[str]:
    """返回实际启动命令；有代理时用 proxychains 包裹。"""
    if not proxy_url:
        return [botapi_binary, *botapi_args]
    proxy = parse_proxy_url(proxy_url)
    wrapper = proxychains_binary()
    if wrapper is None:
        raise ProxyError("未安装 proxychains4，无法启用代理")
    write_proxychains_config(proxy, config_path)
    return [wrapper, "-q", "-f", str(config_path), botapi_binary, *botapi_args]
