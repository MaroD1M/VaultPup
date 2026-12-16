"""当前登录账号的资料、密码与头像 API。"""

from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError

from vaultpup.access import pending as pending_mod
from vaultpup.config import get_settings
from vaultpup.db import users
from vaultpup.db.models import User
from vaultpup.web.auth import (
    COOKIE_NAME,
    SESSION_TTL,
    create_session,
    hash_password,
    require_user,
    verify_password,
)

router = APIRouter(prefix="/api/me", dependencies=[Depends(require_user)])

MAX_AVATAR_BYTES = 5 * 1024 * 1024
AVATAR_SIZE = 512
AVATAR_THUMB_SIZE = 96
AVATAR_MIME = "image/webp"


def _user(username: str) -> User:
    row = users.get_by_username(username)
    if row is None:
        raise HTTPException(status_code=401, detail="未登录或会话已过期")
    return row


def _audit(action: str, user: User, *, detail: dict | None = None) -> None:
    pending_mod.audit(
        action,
        actor=user.username,
        target=f"user:{user.id}",
        detail=json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
    )


def _issue_session(response: Response, user: User, *, secure: bool = False) -> None:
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
        secure=secure,
    )


def _next_session(response: Response, username: str, *, secure: bool = False) -> dict:
    record = _user(username)
    _issue_session(response, record, secure=secure)
    return users.profile_dict(record)


def _validate_username(value: str) -> str:
    username = value.strip()
    if len(username) < 2 or len(username) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需为 2–32 个字符")
    if any(ch.isspace() or ord(ch) < 32 for ch in username):
        raise HTTPException(status_code=400, detail="用户名不能包含空白或控制字符")
    return username


def _avatar_dir() -> Path:
    path = get_settings().data_dir / "profile" / "avatars"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _avatar_files(user: User) -> list[Path]:
    return list(_avatar_dir().glob(f"user-{user.id}-*.webp"))


def _render_avatar(data: bytes, user: User, version: int) -> Path:
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width < 32 or opened.height < 32:
                raise HTTPException(status_code=400, detail="头像尺寸至少为 32×32")
            if opened.width * opened.height > 24_000_000:
                raise HTTPException(status_code=400, detail="头像尺寸过大")
            image = ImageOps.exif_transpose(opened).convert("RGBA")
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="无法识别图片格式") from exc

    square = ImageOps.fit(
        image,
        (AVATAR_SIZE, AVATAR_SIZE),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )
    directory = _avatar_dir()
    destination = directory / f"user-{user.id}-{version}.webp"
    square.save(destination, "WEBP", quality=88, method=6)
    thumb = square.resize(
        (AVATAR_THUMB_SIZE, AVATAR_THUMB_SIZE),
        Image.Resampling.LANCZOS,
    )
    thumb.save(directory / f"user-{user.id}-{version}.thumb.webp", "WEBP", quality=82)
    return destination


@router.patch("/profile")
def update_profile(
    body: dict,
    response: Response,
    request: Request,
    username: str = Depends(require_user),
) -> dict:
    user = _user(username)
    next_username = body.get("username")
    next_display = body.get("display_name")
    if next_username is not None and str(next_username) != user.username:
        next_username = _validate_username(str(next_username))
    else:
        next_username = user.username
    if next_display is not None:
        next_display = str(next_display).strip()
        if len(next_display) > 128:
            raise HTTPException(status_code=400, detail="显示名过长")
    else:
        next_display = user.display_name

    username_changed = next_username != user.username
    display_changed = (next_display or None) != (user.display_name or None)
    if not username_changed and not display_changed:
        return users.profile_dict(user)

    if username_changed:
        current = str(body.get("current_password") or "")
        if not verify_password(current, user.password_hash):
            raise HTTPException(status_code=400, detail="当前密码不正确")
        if users.get_by_username(next_username) is not None:
            raise HTTPException(status_code=400, detail="用户名已存在")

    updated = users.update_profile(
        user.id,
        username=next_username,
        display_name=next_display or None,
        bump_session=username_changed,
    )
    _audit(
        "profile.update",
        updated,
        detail={
            "username_changed": username_changed,
            "display_name_changed": display_changed,
        },
    )
    if username_changed:
        _issue_session(response, updated, secure=request.url.scheme == "https")
    return users.profile_dict(updated)


@router.post("/password")
def change_password(
    body: dict,
    response: Response,
    request: Request,
    username: str = Depends(require_user),
) -> dict:
    user = _user(username)
    current = str(body.get("current_password") or "")
    new_password = str(body.get("new_password") or "")
    confirm = body.get("confirm_password")
    if not verify_password(current, user.password_hash):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    if len(new_password) < 8 or len(new_password) > 128:
        raise HTTPException(status_code=400, detail="新密码长度需为 8–128 个字符")
    if confirm is not None and new_password != str(confirm):
        raise HTTPException(status_code=400, detail="两次输入的新密码不一致")
    if verify_password(new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")

    updated = users.update_password(user.id, hash_password(new_password))
    _audit("password.change", updated)
    _issue_session(response, updated, secure=request.url.scheme == "https")
    return {"ok": True, "profile": users.profile_dict(updated)}


@router.get("/avatar")
def get_avatar(username: str = Depends(require_user)) -> FileResponse:
    user = _user(username)
    if not user.avatar_path:
        raise HTTPException(status_code=404, detail="未设置头像")
    path = Path(user.avatar_path)
    if not path.is_absolute():
        path = get_settings().data_dir / path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="头像不存在")
    return FileResponse(
        path,
        media_type=AVATAR_MIME,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.put("/avatar")
async def upload_avatar(
    file: UploadFile = File(...),
    username: str = Depends(require_user),
) -> dict:
    user = _user(username)
    data = await file.read(MAX_AVATAR_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="请选择头像图片")
    if len(data) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail="头像不能超过 5MB")

    version = int(user.avatar_version or 0) + 1
    destination = await asyncio.to_thread(_render_avatar, data, user, version)
    old_files = _avatar_files(user)
    stored = destination.relative_to(get_settings().data_dir).as_posix()
    updated = users.update_avatar(user.id, stored)
    for old in old_files:
        if old != destination:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
    _audit("avatar.update", updated, detail={"version": updated.avatar_version})
    return users.profile_dict(updated)


@router.delete("/avatar")
def delete_avatar(username: str = Depends(require_user)) -> dict:
    user = _user(username)
    old_files = _avatar_files(user)
    updated = users.update_avatar(user.id, None)
    for old in old_files:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass
    _audit("avatar.delete", updated)
    return users.profile_dict(updated)
