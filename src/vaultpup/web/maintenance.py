"""维护模式：备份恢复期间拒绝新请求，避免并发读写被替换中的数据库。"""

from __future__ import annotations

import asyncio

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

MAINTENANCE_DETAIL = "VaultPup 正在恢复备份，请稍候；完成后需要重启容器。"

_state = {"active": False}
_active_requests = 0
_drain_waiters: list[asyncio.Event] = []


def is_maintenance() -> bool:
    return _state["active"]


def enter_maintenance() -> None:
    _state["active"] = True


def exit_maintenance() -> None:
    _state["active"] = False


def _request_started() -> None:
    global _active_requests
    _active_requests += 1


def _request_finished() -> None:
    global _active_requests
    _active_requests = max(0, _active_requests - 1)
    for event in _drain_waiters:
        event.set()
    _drain_waiters.clear()


async def wait_for_requests_to_drain(
    *, keep_current: bool = True, timeout: float = 15.0
) -> bool:
    target = 1 if keep_current else 0
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.0, timeout)
    while _active_requests > target:
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        event = asyncio.Event()
        _drain_waiters.append(event)
        try:
            await asyncio.wait_for(event.wait(), timeout=remaining)
        except asyncio.TimeoutError:
            return False
    return True


class MaintenanceMiddleware(BaseHTTPMiddleware):
    """维护期间阻断业务请求，但保持 /healthz 为 200 避免容器被中途重启。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not is_maintenance():
            _request_started()
            try:
                return await call_next(request)
            finally:
                _request_finished()

        path = request.url.path
        headers = {"Retry-After": "30"}
        if path == "/api/backup/restore/status":
            return await call_next(request)
        if path == "/healthz":
            return JSONResponse(
                {
                    "status": "maintenance",
                    "db": False,
                    "bot_api": False,
                    "bot_api_mode": "maintenance",
                    "message": MAINTENANCE_DETAIL,
                },
                headers=headers,
            )
        if path.startswith("/api/"):
            return JSONResponse(
                {"detail": MAINTENANCE_DETAIL, "maintenance": True},
                status_code=503,
                headers=headers,
            )
        return Response(
            MAINTENANCE_DETAIL,
            status_code=503,
            media_type="text/plain; charset=utf-8",
            headers=headers,
        )
