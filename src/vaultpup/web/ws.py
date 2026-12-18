"""进程内 WebSocket 广播（实时追加新消息）。

单 uvicorn 进程内足够；若将来多进程，可替换为 DB 轮询/Redis。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import COOKIE_NAME, session_is_valid

router = APIRouter()


class Hub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def notify(self, payload: dict[str, Any]) -> None:
        """从同步路由/线程安全地安排广播；无客户端事件循环时静默忽略。"""
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self.broadcast(payload), loop)
            except RuntimeError:
                pass

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        clients = list(self._clients)

        async def send_one(ws: WebSocket) -> WebSocket | None:
            try:
                await asyncio.wait_for(ws.send_json(payload), timeout=5.0)
            except Exception:  # noqa: BLE001
                return ws
            return None

        results = await asyncio.gather(*(send_one(ws) for ws in clients))
        for ws in results:
            if ws is not None:
                self._clients.discard(ws)


_hub = Hub()


def get_hub() -> Hub:
    return _hub


def notify_all(payload: dict[str, Any]) -> None:
    _hub.notify(payload)


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    origin = ws.headers.get("origin")
    host = ws.headers.get("host")
    if origin and host:
        from urllib.parse import urlsplit

        allowed_hosts = {host.lower()}
        try:
            public_base = str(
                get_settings_service().get_plain("public_base_url") or ""
            ).strip()
            if public_base:
                public_host = urlsplit(public_base).netloc.lower()
                if public_host:
                    allowed_hosts.add(public_host)
        except Exception:  # noqa: BLE001
            pass
        if urlsplit(origin).netloc.lower() not in allowed_hosts:
            await ws.close(code=4403)
            return
    if not get_settings_service().is_onboarded():
        await ws.close(code=4403)
        return
    token = ws.cookies.get(COOKIE_NAME)
    if not session_is_valid(token):
        await ws.close(code=4401)
        return
    await _hub.connect(ws)
    last_check = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            if now - last_check >= 10.0:
                last_check = now
                if not session_is_valid(token):
                    await ws.close(code=4401)
                    break
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=5.0)
            except asyncio.TimeoutError:
                continue
    except WebSocketDisconnect:
        _hub.disconnect(ws)
    except Exception:  # noqa: BLE001
        _hub.disconnect(ws)
    finally:
        _hub.disconnect(ws)
