"""自定义表情只读 API：GET /api/custom-emoji/{custom_emoji_id}。

主代理在 SPA 兜底路由之前 ``include_router(custom_emoji_routes.router)`` 即可。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response

from vaultpup.db import custom_emojis
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])

_CACHE_CONTROL = "private, max-age=31536000, immutable"


@router.get("/custom-emoji/{custom_emoji_id}")
def get_custom_emoji(custom_emoji_id: str) -> Response:
    row = custom_emojis.get(custom_emoji_id)
    if row is None or row.status != "ready":
        raise HTTPException(status_code=404, detail="自定义表情不存在或尚未就绪")

    thumb = Path(row.thumb_path) if row.thumb_path else None
    if thumb is not None and thumb.is_file():
        return FileResponse(
            thumb,
            media_type="image/webp",
            headers={
                "Cache-Control": _CACHE_CONTROL,
                "X-Content-Type-Options": "nosniff",
            },
        )

    blob = Path(row.blob_path) if row.blob_path else None
    if blob is None or not blob.is_file():
        raise HTTPException(status_code=404, detail="自定义表情不存在或尚未就绪")
    return FileResponse(
        blob,
        media_type=row.mime or "application/octet-stream",
        headers={"Cache-Control": _CACHE_CONTROL},
    )
