"""媒体状态与重试 API：/api/media/{id}/status 与 /api/media/{id}/retry。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.access import pending as pending_mod
from vaultpup.db import repository
from vaultpup.sync import queue
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/media", dependencies=[Depends(require_user)])


def _download_payload(media) -> dict:
    message = repository.get_message(media.message_id)
    return {
        "media_id": media.id,
        "source": "bot",
        "file_id": media.telegram_file_id,
        "file_unique_id": media.telegram_file_unique_id,
        "kind": media.kind,
        "sticker_format": media.sticker_format,
        "chat_id": getattr(message, "tg_chat_id", None),
        "message_id": media.message_id,
    }


def _error_code(error: str | None) -> str | None:
    text = (error or "").lower()
    if not text:
        return None
    if "缺少 telegram 文件标识" in text or "缺少下载标识" in text:
        return "missing_file_id"
    if "配额" in text:
        return "quota"
    if "文件过大" in text or "too big" in text or "too large" in text:
        return "too_large"
    if "超时" in text or "timeout" in text:
        return "timeout"
    if "file reference" in text or "file is not found" in text or "wrong file" in text:
        return "file_expired"
    if "download failed" in text:
        return "download_failed"
    return "unknown"


def _stage(media, job) -> str:
    if media.status == "ready":
        return "ready"
    if job is not None:
        if job.status == "pending":
            return "retry_waiting" if job.attempts > 0 or media.status == "failed" else "queued"
        if job.status == "running":
            return "transcode" if job.type == "transcode" else "download"
        if job.status == "cancelled":
            return "stopped"
    if media.status == "failed":
        return "failed"
    if media.status == "downloading":
        return "download"
    return "pending"


@router.get("/{media_id}/status")
def media_status(media_id: int) -> dict:
    media = repository.get_media(media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    job = queue.latest_for_key(f"download:{media.id}")
    position = queue.queue_position(job.id) if job is not None else None
    code = _error_code(media.error)
    return {
        "id": media.id,
        "status": media.status,
        "error": media.error,
        "error_code": code,
        "stage": _stage(media, job),
        "queue_position": position,
        "job_id": job.id if job is not None else None,
        "job_status": job.status if job is not None else None,
        "attempts": job.attempts if job is not None else 0,
        "max_attempts": job.max_attempts if job is not None else 0,
        "next_retry_at": (
            job.next_run_at.isoformat()
            if job is not None and job.status == "pending" and job.attempts > 0
            else None
        ),
        "retryable": bool(media.telegram_file_id)
        and code not in {"missing_file_id", "quota", "too_large", "file_expired"},
    }


@router.post("/{media_id}/retry")
def retry_media(media_id: int, force: bool = False) -> dict:
    media = repository.get_media(media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    if media.status == "ready" and media.blob_path:
        raise HTTPException(status_code=409, detail="媒体已就绪，无需重试")
    if not media.telegram_file_id:
        raise HTTPException(status_code=400, detail="媒体缺少下载标识，无法重试")

    job = queue.latest_for_key(f"download:{media.id}")
    if job is not None and job.status == "running":
        raise HTTPException(status_code=409, detail="媒体正在下载，请先停止后续重试")
    if job is not None and job.status == "pending":
        if not force:
            raise HTTPException(status_code=409, detail="媒体正在排队/等待重试，可使用立即重试")
        if not queue.retry(job.id):
            raise HTTPException(status_code=409, detail="无法立即重试该任务")
        repository.reset_media_for_retry(media.id)
        return {"ok": True, "job_id": job.id, "status": "pending"}
    if job is not None and job.status in ("failed", "cancelled"):
        if not queue.retry(job.id):
            raise HTTPException(status_code=409, detail="任务仍在收尾，请稍后重试")
        repository.reset_media_for_retry(media.id)
        return {"ok": True, "job_id": job.id, "status": "pending"}

    job_id, state = queue.requeue(
        "download",
        _download_payload(media),
        dedup_key=f"download:{media.id}",
        priority=queue.media_priority(media.kind, media.size_bytes),
    )
    if state == "active":
        raise HTTPException(status_code=409, detail="该媒体已有下载任务进行中")
    repository.reset_media_for_retry(media.id)
    return {"ok": True, "job_id": job_id, "status": "pending"}


@router.delete("/{media_id}")
async def remove_media(media_id: int, user: str = Depends(require_user)) -> dict:
    media = repository.get_media(media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    if media.status == "ready" and media.blob_path:
        raise HTTPException(status_code=409, detail="媒体已就绪，请使用消息删除")
    message_id = repository.delete_media(media_id)
    if message_id is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    pending_mod.audit("media.remove", actor=user, target=f"media:{media_id}")
    try:
        from vaultpup.web.serialize import message_dict
        from vaultpup.web.ws import get_hub

        message = repository.get_message(message_id)
        if message is not None:
            await get_hub().broadcast(
                {"type": "message", "item": message_dict(message)}
            )
    except Exception:
        pass
    return {"ok": True, "message_id": message_id}


@router.post("/{media_id}/stop")
def stop_media(media_id: int) -> dict:
    media = repository.get_media(media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    job = queue.latest_for_key(f"download:{media.id}")
    if job is None:
        raise HTTPException(status_code=404, detail="该媒体没有可停止的任务")
    if queue.stop(job.id) is None:
        raise HTTPException(status_code=409, detail="任务已结束，无法停止")
    if media.status != "ready":
        repository.mark_media_failed(media.id, "已停止自动重试")
    return {"ok": True, "job_id": job.id, "status": "cancelled"}
