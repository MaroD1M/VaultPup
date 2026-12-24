"""CSRF 防护：双提交 Cookie。

写操作（POST/PUT/PATCH/DELETE）请求 `/api/*` 时必须同时携带
`vaultpup_csrf` Cookie 与等值的 `X-CSRF-Token` 请求头；登录与引导接口豁免。
所有响应在缺少 Cookie 时都会下发新的 token，便于已有会话补发。
"""

from __future__ import annotations

import secrets

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

CSRF_COOKIE_NAME = "vaultpup_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_EXEMPT_PATHS = {"/api/login"}
_EXEMPT_PREFIXES = ("/api/setup/", "/api/public/collect/")


def _is_exempt(path: str) -> bool:
    return path in _EXEMPT_PATHS or path == "/api/setup" or path.startswith(_EXEMPT_PREFIXES)


def _set_csrf_cookie(request: Request, response: Response) -> None:
    response.set_cookie(
        CSRF_COOKIE_NAME,
        secrets.token_urlsafe(32),
        path="/",
        httponly=False,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
        method = request.method.upper()
        path = request.url.path

        if method not in _SAFE_METHODS and path.startswith("/api/") and not _is_exempt(path):
            header_token = request.headers.get(CSRF_HEADER_NAME)
            if (
                not cookie_token
                or not header_token
                or not secrets.compare_digest(cookie_token, header_token)
            ):
                response = JSONResponse(status_code=403, content={"detail": "CSRF 校验失败"})
                if not cookie_token:
                    _set_csrf_cookie(request, response)
                return response

        out = await call_next(request)
        if not cookie_token:
            _set_csrf_cookie(request, out)
        return out
