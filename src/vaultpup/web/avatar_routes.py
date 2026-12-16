"""缓存头像只读 API：GET /api/avatars/{kind}/{tg_id}。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response

from vaultpup.db import avatars
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/avatars", dependencies=[Depends(require_user)])

_CACHE_CONTROL = "private, max-age=604800"
_HEADERS = {
    "Cache-Control": _CACHE_CONTROL,
    "X-Content-Type-Options": "nosniff",
}


def _avatar_file(kind: str, tg_id: int) -> tuple[Path, str]:
    if kind not in avatars.KINDS:
        raise HTTPException(status_code=404, detail="头像不存在")

    row = avatars.get(kind, tg_id)
    if row is None or row.status != "ready":
        raise HTTPException(status_code=404, detail="头像不存在")

    thumb = Path(row.thumb_path) if row.thumb_path else None
    if thumb is not None and thumb.is_file():
        return thumb, "image/webp"

    blob = Path(row.blob_path) if row.blob_path else None
    if blob is None or not blob.is_file():
        raise HTTPException(status_code=404, detail="头像不存在")
    return blob, row.mime or "application/octet-stream"


@router.head("/{kind}/{tg_id}")
def head_avatar(kind: str, tg_id: int) -> Response:
    headers = {**_HEADERS, "X-Avatar-Available": "1"}
    try:
        _avatar_file(kind, tg_id)
    except HTTPException:
        headers["X-Avatar-Available"] = "0"
    return Response(status_code=200, headers=headers)


@router.get("/{kind}/{tg_id}")
def get_avatar(kind: str, tg_id: int) -> Response:
    path, media_type = _avatar_file(kind, tg_id)
    return FileResponse(path, media_type=media_type, headers=_HEADERS)
