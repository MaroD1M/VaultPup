"""只读分享链接 API。

``router`` 为需登录的分享管理路由（挂在 ``/api``）；``public_router`` 为无需
鉴权的只读公开路由（挂在 ``/api/public``），仅提供 GET，不暴露任何写操作。
主代理在 SPA 兜底路由之前分别 include 这两个 router 即可。
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse

from vaultpup.access import pending as pending_mod
from vaultpup.access.rate_limit import RateLimiter
from vaultpup.db import share_repo
from vaultpup.web.auth import require_user

_INLINE_MIME = {
    "image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime", "audio/mpeg", "audio/ogg", "audio/wav",
    "application/pdf",
}

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])
public_router = APIRouter(prefix="/api/public", tags=["public"])
_public_limiter = RateLimiter()
_PUBLIC_IP_LIMIT = 300
_PUBLIC_PASSWORD_LIMIT = 10


@router.post("/share")
def create_share(body: dict[str, Any]) -> dict:
    try:
        return share_repo.create_share(
            body.get("scope_type"),
            body.get("scope_id"),
            body.get("expires_in"),
            body.get("password"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/share")
def list_shares() -> dict:
    return {"items": share_repo.list_shares()}


@router.delete("/share/{token}")
def revoke_share(token: str) -> dict:
    if not share_repo.revoke_share(token):
        raise HTTPException(status_code=404, detail="分享不存在")
    return {"ok": True}


@router.post("/share/bulk-revoke")
def bulk_revoke_shares(body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    raw = body.get("tokens")
    if not isinstance(raw, list) or not raw:
        raise HTTPException(status_code=400, detail="tokens 必须是非空字符串数组")
    tokens: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > 256:
            raise HTTPException(status_code=400, detail="tokens 必须是非空字符串数组")
        if item not in seen:
            seen.add(item)
            tokens.append(item)
    if len(tokens) > 200:
        raise HTTPException(status_code=400, detail="一次最多操作 200 个分享链接")
    revoked = share_repo.revoke_shares(tokens)
    pending_mod.audit(
        "share.bulk.revoke", actor=user, target=f"{len(tokens)} shares",
        detail=f"revoked={revoked}",
    )
    return {"ok": True, "revoked": revoked}


@public_router.get("/share/{token}")
def public_share(
    token: str,
    request: Request,
    response: Response,
    x_share_password: str | None = Header(None, alias="X-Share-Password"),
) -> dict:
    ip = request.client.host if request.client else "unknown"
    if not _public_limiter.allow(f"share:ip:{ip}", _PUBLIC_IP_LIMIT, 60.0):
        raise HTTPException(status_code=429, detail="访问过于频繁，请稍后再试")
    if x_share_password is not None and not _public_limiter.allow(
        f"share:pw:{token}:{ip}", _PUBLIC_PASSWORD_LIMIT, 60.0
    ):
        raise HTTPException(status_code=429, detail="密码尝试过多，请稍后再试")
    try:
        data = share_repo.resolve_share(token, x_share_password)
    except share_repo.ShareLocked as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if data is None:
        raise HTTPException(status_code=404, detail="分享不存在或已过期")
    share_repo.record_view(token)
    cookie = share_repo.access_cookie_for(token)
    if cookie:
        response.set_cookie(
            share_repo.share_cookie_name(token),
            cookie,
            max_age=share_repo.SHARE_COOKIE_TTL,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path=f"/api/public/share/{token}",
        )
    response.headers["Cache-Control"] = "private, no-store"
    return data


@public_router.get("/share/{token}/media/{media_id}")
def public_share_media(
    token: str, media_id: int, request: Request, thumb: bool = False
) -> Response:
    ip = request.client.host if request.client else "unknown"
    if not _public_limiter.allow(f"share-media:ip:{ip}", 600, 60.0) or not (
        _public_limiter.allow(f"share-media:token:{token}", 300, 60.0)
    ):
        raise HTTPException(status_code=429, detail="访问过于频繁，请稍后再试")
    cookie = request.cookies.get(share_repo.share_cookie_name(token))
    try:
        row = share_repo.share_media(token, media_id, cookie)
    except share_repo.ShareLocked as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    use_thumb = bool(thumb and row.thumb_path)
    path = row.thumb_path if use_thumb else (
        getattr(row, "blob_path", None) or getattr(row, "storage_path", None)
    )
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail="媒体不存在")
    media_type = "image/webp" if use_thumb else (row.mime or "application/octet-stream")
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    inline = media_type in _INLINE_MIME
    filename = None
    if not use_thumb and not inline:
        name = Path(row.file_name or "").name.strip()
        name = "".join(ch for ch in name if ch not in "\r\n\t")
        if not name:
            extension = mimetypes.guess_extension(media_type or "") or ""
            if media_type in (None, "", "application/octet-stream"):
                extension = ""
            if extension == ".jpe":
                extension = ".jpg"
            name = f"vaultpup-{media_id}{extension}"
        filename = name
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
        headers=headers,
    )
