"""认证：密码哈希（scrypt）与会话签名（HMAC）。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import Cookie, HTTPException

from vaultpup.settings.service import get_settings_service

COOKIE_NAME = "vaultpup_session"
SESSION_TTL = 14 * 24 * 3600


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, salt_b64, hash_b64 = stored.split("$", 2)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk, expected)


def _signing_key() -> bytes:
    svc = get_settings_service()
    key = svc.get_secret("session_secret")
    if not key:
        key = secrets.token_urlsafe(48)
        svc.set_secret("session_secret", key)
    return key.encode("utf-8")


def create_session(
    username: str,
    *,
    user_id: int | None = None,
    version: int = 0,
) -> str:
    payload: dict[str, int | str] = {
        "u": username,
        "v": int(version),
        "exp": int(time.time()) + SESSION_TTL,
    }
    if user_id is not None:
        payload["uid"] = int(user_id)
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(_signing_key(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def parse_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expect = hmac.new(_signing_key(), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:  # noqa: BLE001
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def _session_payload(token: str | None) -> dict | None:
    payload = parse_session(token)
    if not payload:
        return None
    from vaultpup.db import users

    row = users.get_by_username(str(payload.get("u") or ""))
    if row is None:
        return None
    if int(payload.get("v", 0)) != int(row.session_version or 0):
        return None
    return payload


def session_is_valid(token: str | None) -> bool:
    return _session_payload(token) is not None


def optional_user(vaultpup_session: str | None = Cookie(default=None)) -> str | None:
    payload = _session_payload(vaultpup_session)
    return str(payload.get("u")) if payload else None


def require_user(vaultpup_session: str | None = Cookie(default=None)) -> str:
    svc = get_settings_service()
    if not svc.is_onboarded():
        raise HTTPException(status_code=403, detail="尚未完成引导")
    user = optional_user(vaultpup_session)
    if not user:
        raise HTTPException(status_code=401, detail="未登录或会话已过期")
    return user
