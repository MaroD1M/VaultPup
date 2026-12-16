"""登录 / 登出 / 当前用户。"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from vaultpup.access.rate_limit import RateLimiter
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import (
    COOKIE_NAME,
    SESSION_TTL,
    create_session,
    optional_user,
    verify_password,
)

router = APIRouter(prefix="/api")
_LOGIN_LIMIT = 5
_LOGIN_WINDOW = 60.0
_login_limiter = RateLimiter()
_login_lock = threading.Lock()


def _login_keys(request: Request, username: str) -> tuple[str, str]:
    ip = request.client.host if request.client else "unknown"
    name = username.strip().lower()[:64] or "blank"
    return f"login-ip:{ip}", f"login-user:{name}"


def _cookie_secure(request: Request) -> bool:
    return request.url.scheme == "https"


@router.post("/login")
def login(body: dict, response: Response, request: Request) -> dict:
    svc = get_settings_service()
    if not svc.is_onboarded():
        raise HTTPException(status_code=409, detail="尚未完成引导，请先访问 /setup")
    raw_username = body.get("username")
    raw_password = body.get("password")
    if not isinstance(raw_username, str) or not isinstance(raw_password, str):
        raise HTTPException(status_code=400, detail="用户名或密码格式错误")
    username, password_hash = svc.get_admin()
    ip_key, user_key = _login_keys(request, str(username))
    with _login_lock:
        allowed = _login_limiter.allow(ip_key, _LOGIN_LIMIT, _LOGIN_WINDOW)
        allowed = _login_limiter.allow(user_key, _LOGIN_LIMIT, _LOGIN_WINDOW) and allowed
    if not allowed:
        raise HTTPException(status_code=429, detail="登录尝试过多，请稍后再试")
    if raw_username != username or not verify_password(raw_password, password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    from vaultpup.db import users

    user = users.get_by_username(str(username))
    if user is None:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    with _login_lock:
        _login_limiter.reset(ip_key)
        _login_limiter.reset(user_key)
    token = create_session(
        user.username,
        user_id=user.id,
        version=int(user.session_version or 0),
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
    )
    return {"ok": True, "username": user.username}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    from vaultpup.web.auth import parse_session

    payload = parse_session(request.cookies.get(COOKIE_NAME))
    if payload and payload.get("u"):
        from vaultpup.db import users

        users.bump_session_version(str(payload["u"]))
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
    )
    return {"ok": True}


@router.get("/me")
def me(user: str | None = Depends(optional_user)) -> dict:
    svc = get_settings_service()
    from vaultpup.db import users

    record = users.get_by_username(user) if user else None
    payload = users.profile_dict(record) if record else {
        "id": None,
        "username": None,
        "display_name": None,
        "avatar_url": None,
        "avatar_version": 0,
        "is_admin": False,
    }
    return {
        "onboarded": svc.is_onboarded(),
        "username": user,
        **payload,
        "timezone": svc.get_timezone(),
        "mask_all_media": svc.get_mask_all_media(),
        "language": svc.get_language(),
    }
