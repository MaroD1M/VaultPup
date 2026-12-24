"""主路由：健康检查、消息 API、子路由装配、SPA 静态托管。"""

from __future__ import annotations

import mimetypes
import os
import re
import shutil
import threading
from datetime import timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from vaultpup.web.access_routes import router as access_router
from vaultpup.web.appearance_routes import router as appearance_router
from vaultpup.web.auth import require_user
from vaultpup.web.auth_routes import router as auth_router
from vaultpup.web.avatar_routes import router as avatar_router
from vaultpup.web.bulk_routes import router as bulk_router
from vaultpup.web.collection_routes import public_router as collection_public_router
from vaultpup.web.collection_routes import router as collection_router
from vaultpup.web.conversation_routes import router as conversation_router
from vaultpup.web.custom_emoji_routes import router as custom_emoji_router
from vaultpup.web.local_routes import router as local_router
from vaultpup.web.media_routes import router as media_router
from vaultpup.web.org_routes import router as org_router
from vaultpup.web.profile_routes import router as profile_router
from vaultpup.web.reminder_routes import router as reminder_router
from vaultpup.web.saved_search_routes import router as saved_search_router
from vaultpup.web.search_routes import router as search_router
from vaultpup.web.security_routes import router as security_router
from vaultpup.web.serialize import job_dict, message_dict
from vaultpup.web.settings_routes import router as settings_router
from vaultpup.web.setup import router as setup_router
from vaultpup.web.share_routes import public_router as share_public_router
from vaultpup.web.share_routes import router as share_router
from vaultpup.web.system_routes import router as system_router
from vaultpup.web.views import index_html
from vaultpup.web.ws import router as ws_router

router = APIRouter()
_GIF_LOCKS: dict[int, threading.Lock] = {}
_GIF_LOCKS_GUARD = threading.Lock()


def _gif_lock(media_id: int) -> threading.Lock:
    with _GIF_LOCKS_GUARD:
        return _GIF_LOCKS.setdefault(media_id, threading.Lock())
router.include_router(auth_router)
router.include_router(profile_router)
router.include_router(appearance_router)
router.include_router(setup_router)
router.include_router(settings_router)
router.include_router(access_router)
router.include_router(bulk_router)
router.include_router(conversation_router)
router.include_router(search_router)
router.include_router(security_router)
router.include_router(saved_search_router)
router.include_router(org_router)
router.include_router(local_router)
router.include_router(custom_emoji_router)
router.include_router(avatar_router)
router.include_router(media_router)
router.include_router(reminder_router)
router.include_router(share_router)
router.include_router(share_public_router)
router.include_router(collection_router)
router.include_router(collection_public_router)
router.include_router(system_router)
router.include_router(ws_router)

_FRONTEND_DIST = Path(os.environ.get("VAULTPUP_FRONTEND_DIST", "frontend/dist"))
_INLINE_MIME = {
    "image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime", "audio/mpeg", "audio/ogg", "audio/wav",
    "application/pdf",
}


_KIND_EXTENSIONS = {
    "photo": ".jpg",
    "video": ".mp4",
    "animation": ".mp4",
    "video_note": ".mp4",
    "voice": ".ogg",
    "audio": ".mp3",
}


def _safe_download_name(
    media_id: int,
    file_name: str | None,
    mime: str | None,
    kind: str | None = None,
    sticker_format: str | None = None,
) -> str:
    name = Path(file_name or "").name.strip()
    name = "".join(ch for ch in name if ch not in "\r\n\t")
    if name:
        return name
    extension = mimetypes.guess_extension(mime or "") or ""
    if mime in (None, "", "application/octet-stream"):
        extension = ""
    if extension == ".jpe":
        extension = ".jpg"
    if not extension:
        if kind == "sticker":
            fmt = str(sticker_format or "").lower()
            extension = ".tgs" if fmt == "tgs" else ".webm" if fmt == "webm" else ".webp"
        else:
            extension = _KIND_EXTENSIONS.get(str(kind or ""), "")
    return f"vaultpup-{media_id}{extension}"


@router.get("/healthz", response_model=None)
def healthz() -> dict[str, Any] | JSONResponse:
    db_ok = True
    worker_last_seen: str | None = None
    disk: dict[str, int] | None = None
    try:
        from sqlalchemy import text

        from vaultpup.db.session import get_engine

        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    try:
        from vaultpup.config import get_settings
        from vaultpup.settings.service import get_settings_service

        worker_last_seen = get_settings_service().get_state("worker_heartbeat")
        usage = shutil.disk_usage(get_settings().data_dir)
        disk = {"total": usage.total, "free": usage.free}
    except Exception:  # noqa: BLE001 - 可观测字段失败不影响探活
        pass
    bot_api = False
    bot_api_mode = "stopped"
    bot_api_download_limit_mb: int | None = None
    bot_api_note: str | None = None
    try:
        from vaultpup.settings.botapi_manager import (
            OFFICIAL_DOWNLOAD_LIMIT_MB,
            OFFICIAL_DOWNLOAD_LIMIT_NOTE,
            get_manager,
        )

        manager = get_manager()
        bot_api = manager.is_running()
        bot_api_mode = manager.mode()
        if manager.is_official_fallback():
            bot_api_download_limit_mb = OFFICIAL_DOWNLOAD_LIMIT_MB
            bot_api_note = OFFICIAL_DOWNLOAD_LIMIT_NOTE
    except Exception:  # noqa: BLE001
        pass
    worker_ok: bool | None = None
    try:
        from datetime import datetime, timedelta, timezone

        from vaultpup.settings.service import get_settings_service

        svc = get_settings_service()
        if svc.is_onboarded():
            worker_ok = False
            if worker_last_seen:
                try:
                    seen = datetime.fromisoformat(str(worker_last_seen))
                    if seen.tzinfo is None:
                        seen = seen.replace(tzinfo=timezone.utc)
                    worker_ok = datetime.now(timezone.utc) - seen <= timedelta(seconds=120)
                except ValueError:
                    worker_ok = False
    except Exception:  # noqa: BLE001 - 可观测字段失败不影响探活
        worker_ok = None
    healthy = db_ok and (worker_ok is not False)
    bot_api_ok: bool | None = None
    if worker_ok is not None:
        bot_api_ok = bool(bot_api or bot_api_mode == "official_fallback")
    payload = {
        "status": "ok" if healthy and bot_api_ok is not False else "degraded",
        "db": db_ok,
        "worker": worker_ok,
        "bot_api": bot_api,
        "bot_api_ok": bot_api_ok,
        "bot_api_mode": bot_api_mode,
        "bot_api_download_limit_mb": bot_api_download_limit_mb,
        "bot_api_note": bot_api_note,
        "worker_last_seen": worker_last_seen,
        "disk": disk,
    }
    if not healthy:
        return JSONResponse(payload, status_code=503)
    return payload


@router.get("/api/messages")
def list_messages(
    limit: int = 50,
    chat_id: int | None = None,
    type: str | None = None,
    thread_id: int | None = None,
    cursor: int | None = None,
    _: str = Depends(require_user),
) -> dict:
    from vaultpup.db.repository import list_messages as _list

    safe_limit = max(1, min(limit, 200))
    rows = _list(
        limit=safe_limit + 1,
        chat_id=chat_id,
        content_type=type,
        thread_id=thread_id,
        cursor=cursor,
    )
    has_more = len(rows) > safe_limit
    rows = rows[:safe_limit]
    next_cursor = rows[-1].id if has_more and rows else None
    return {
        "items": [message_dict(m) for m in rows],
        "next_cursor": next_cursor,
    }


@router.get("/api/chats")
def list_chats(limit: int = 100, _: str = Depends(require_user)) -> dict:
    from vaultpup.db.repository import list_source_chats

    return {"items": list_source_chats(max(1, min(limit, 200)))}


JOB_STATUSES = {"pending", "running", "done", "failed", "cancelled"}
JOB_TYPE_PATTERN = re.compile(r"^[a-z0-9_]{1,24}$")


class RetryJobsBody(BaseModel):
    ids: list[int] | None = None
    status: str | None = None


def _job_item(job, positions: dict[int, int] | None = None) -> dict:
    item = job_dict(job)
    item["queue_position"] = (
        (positions or {}).get(job.id) if job.status == "pending" else None
    )
    payload = job.payload_json if isinstance(job.payload_json, dict) else {}
    item["media_id"] = payload.get("media_id")
    item["message_id"] = payload.get("message_id")
    item["kind"] = payload.get("kind")
    item["updated_at"] = job.updated_at.isoformat() if job.updated_at else None
    item["started_at"] = job.started_at.isoformat() if job.started_at else None
    item["duration_ms"] = None
    if job.status in ("done", "failed") and job.started_at and job.updated_at:
        started = job.started_at
        updated = job.updated_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        duration = (updated - started).total_seconds() * 1000
        item["duration_ms"] = int(round(duration)) if duration >= 0 else None
    return item


@router.get("/api/jobs")
def list_jobs(
    status: str | None = None,
    type: str | None = None,
    limit: int = 100,
    offset: int = 0,
    failed_first: bool = False,
    _: str = Depends(require_user),
) -> dict:
    from vaultpup.sync import queue

    if status is not None and status not in JOB_STATUSES:
        raise HTTPException(status_code=400, detail="非法任务状态")
    if type is not None and not JOB_TYPE_PATTERN.fullmatch(type):
        raise HTTPException(status_code=400, detail="非法任务类型")
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit 必须在 1-200 之间")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset 不能为负数")
    rows, total = queue.list_jobs_page(
        status=status,
        job_type=type,
        limit=limit,
        offset=offset,
        failed_first=failed_first,
    )
    next_offset = offset + len(rows) if offset + len(rows) < total else None
    positions = queue.queue_positions()
    return {
        "items": [_job_item(j, positions) for j in rows],
        "stats": queue.stats_detailed(),
        "total": total,
        "next_offset": next_offset,
    }


@router.post("/api/jobs/retry")
def retry_jobs(body: RetryJobsBody, _: str = Depends(require_user)) -> dict:
    from vaultpup.sync import queue

    if body.status is not None and body.status != "failed":
        raise HTTPException(status_code=400, detail="批量重试仅支持 failed")
    if body.ids is None and body.status is None:
        raise HTTPException(status_code=400, detail="需要提供 ids 或 status=failed")
    if body.ids is not None and any(job_id <= 0 for job_id in body.ids):
        raise HTTPException(status_code=400, detail="任务 ID 必须为正整数")
    changed, skipped = queue.retry_failed(body.ids, status=body.status)
    return {"changed": changed, "skipped": skipped}


@router.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: int, _: str = Depends(require_user)) -> dict:
    from vaultpup.sync import queue

    job = queue.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="任务正在运行，请先停止后续重试")
    if not queue.retry(job_id):
        raise HTTPException(status_code=409, detail="任务当前无法重试")
    return {"ok": True}


@router.post("/api/jobs/{job_id}/stop")
def stop_job(job_id: int, _: str = Depends(require_user)) -> dict:
    from vaultpup.db import repository
    from vaultpup.sync import queue

    job = queue.get_job(job_id)
    if queue.stop(job_id) is None:
        raise HTTPException(status_code=409, detail="任务不存在或已结束")
    if job is not None:
        payload = job.payload_json if isinstance(job.payload_json, dict) else {}
        try:
            if job.type == "download" and isinstance(payload.get("media_id"), int):
                media = repository.get_media(payload["media_id"])
                if media is not None and media.status != "ready":
                    repository.mark_media_failed(media.id, "任务已停止")
            elif job.type == "custom_emoji" and payload.get("custom_emoji_id"):
                from vaultpup.db import custom_emojis

                custom_emojis.mark_failed(str(payload["custom_emoji_id"]), "任务已停止")
            elif job.type == "avatar":
                from vaultpup.db import avatars as avatar_repo

                kind = payload.get("kind")
                tg_id = payload.get("tg_id")
                if kind in avatar_repo.KINDS and isinstance(tg_id, int):
                    avatar_repo.fail(kind, tg_id, "任务已停止")
        except Exception:  # noqa: BLE001 - 停止任务后的状态同步失败不影响取消结果
            pass
    return {"ok": True, "status": "cancelled"}


@router.get("/media/{media_id}")
def media_file(
    media_id: int,
    thumb: bool = False,
    format: str | None = None,
    _: str = Depends(require_user),
) -> Response:
    from vaultpup.config import get_settings
    from vaultpup.db.repository import get_media
    from vaultpup.media import stickers, thumbs

    row = get_media(media_id)
    if row is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    if format == "gif":
        if row.kind != "sticker" or not row.blob_path or not Path(row.blob_path).is_file():
            raise HTTPException(status_code=404, detail="GIF 仅支持已就绪贴纸")
        dest = get_settings().media_dir / "stickers" / f"{media_id}.gif"
        with _gif_lock(media_id):
            if not dest.is_file():
                try:
                    if row.sticker_format == "tgs":
                        stickers.tgs_to_image(Path(row.blob_path), dest, "gif")
                    elif row.sticker_format == "webm":
                        thumbs.video_gif(Path(row.blob_path), dest)
                    else:
                        thumbs.image_gif(Path(row.blob_path), dest)
                except Exception as exc:  # noqa: BLE001
                    raise HTTPException(status_code=500, detail=f"GIF 转码失败: {exc}") from exc
        return FileResponse(
            dest,
            media_type="image/gif",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, max-age=604800",
            },
        )
    path: str | None
    if thumb and row.thumb_path:
        path = row.thumb_path
    else:
        path = row.blob_path
        thumb = False
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail="媒体尚未就绪")
    if thumb:
        media_type = mimetypes.guess_type(str(path))[0] or "image/webp"
    else:
        media_type = row.mime or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    cache_headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=604800",
    }
    if thumb:
        return FileResponse(
            path,
            media_type=media_type,
            headers=cache_headers,
        )
    return FileResponse(
        path,
        media_type=media_type,
        filename=_safe_download_name(media_id, row.file_name, media_type, row.kind, row.sticker_format),
        content_disposition_type="inline" if media_type in _INLINE_MIME else "attachment",
        headers=cache_headers,
    )


# 仅 Bot 身份：不支持通过用户号抓取 t.me 链接/历史（避免账号风险）。


def _static_cache_control(full_path: str) -> str:
    if full_path.startswith("assets/"):
        return "public, max-age=31536000, immutable"
    if full_path in ("index.html", "sw.js", "registerSW.js", "manifest.webmanifest"):
        return "no-cache"
    if full_path.endswith(".html"):
        return "no-cache"
    return "public, max-age=604800"


@router.get("/{full_path:path}", response_class=HTMLResponse, response_model=None)
def spa(full_path: str) -> Response:
    if full_path.startswith(("api/", "healthz", "media/", "ws")):
        raise HTTPException(status_code=404, detail="Not Found")
    root = _FRONTEND_DIST.resolve()
    candidate = (root / full_path).resolve()
    if (
        full_path
        and candidate.is_relative_to(root)
        and candidate.is_file()
    ):
        return FileResponse(
            candidate,
            headers={"Cache-Control": _static_cache_control(full_path)},
        )
    index = root / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})
