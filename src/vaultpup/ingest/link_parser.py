"""解析 t.me / telegram.me 链接（仅白名单域名，防 SSRF）。

仅用于管理员命令中按链接识别用户名，不发起任何网络抓取（产品仅 Bot 身份）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

_ALLOWED_HOSTS = {"t.me", "telegram.me", "www.t.me"}
_RE_PRIVATE = re.compile(r"^/c/(?P<internal>\d+)(?:/(?P<msg>\d+))?")
_RE_PUBLIC = re.compile(r"^/(?P<user>[A-Za-z0-9_]{3,})(?:/(?P<msg>\d+))?")
_RE_JOINCHAT = re.compile(r"^/\+[A-Za-z0-9_-]+$")


@dataclass(slots=True)
class ResolvedTarget:
    kind: str            # public | private | invite
    user: str | None = None
    internal_id: int | None = None
    message_id: int | None = None
    raw: str = ""


def parse(url: str) -> ResolvedTarget:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https", "") or parsed.netloc.lower() not in _ALLOWED_HOSTS:
        if parsed.netloc.lower() not in _ALLOWED_HOSTS:
            raise ValueError("仅支持 t.me / telegram.me 链接")
    path = parsed.path or ""

    if _RE_JOINCHAT.match(path):
        return ResolvedTarget(kind="invite", raw=url)
    m = _RE_PRIVATE.match(path)
    if m:
        return ResolvedTarget(
            kind="private",
            internal_id=int(m.group("internal")),
            message_id=int(m.group("msg")) if m.group("msg") else None,
            raw=url,
        )
    m = _RE_PUBLIC.match(path)
    if m:
        return ResolvedTarget(
            kind="public",
            user=m.group("user"),
            message_id=int(m.group("msg")) if m.group("msg") else None,
            raw=url,
        )
    raise ValueError(f"无法解析的链接: {url}")
