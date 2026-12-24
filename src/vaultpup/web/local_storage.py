"""本地会话附件落盘：统一文件限制、命名清洗、缩略图与清理。"""

from __future__ import annotations

import asyncio
import mimetypes
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from vaultpup.config import get_settings
from vaultpup.db.models import LocalThreadAttachment
from vaultpup.logging import get_logger
from vaultpup.media import thumbs
from vaultpup.settings.service import get_settings_service

MAX_TEXT = 10_000

log = get_logger(__name__)


def attachment_root() -> Path:
    root = get_settings().data_dir / "local" / "attachments"
    root.mkdir(parents=True, exist_ok=True)
    return root


def thread_root(thread_id: int) -> Path:
    root = get_settings().data_dir / "local" / "threads" / str(thread_id)
    root.mkdir(parents=True, exist_ok=True)
    return root


def sanitize_name(value: Any, fallback: str) -> str:
    name = Path(str(value or "")).name.strip()
    name = "".join(ch for ch in name if ch not in "\r\n\t")
    return name[:200] or fallback


def clean_mime(value: Any) -> str | None:
    mime = str(value or "").strip().lower()[:255]
    if not mime or any(ord(ch) < 32 or ch in " \t;" for ch in mime):
        return None
    if "/" not in mime or mime.startswith("/") or mime.endswith("/"):
        return None
    return mime


def extension_for(name: str, mime: str | None) -> str:
    suffix = Path(name).suffix.lower()
    if suffix and len(suffix) <= 9 and suffix[1:].isalnum():
        return suffix
    guessed = mimetypes.guess_extension(mime or "") or ""
    if guessed == ".jpe":
        guessed = ".jpg"
    return guessed


def limits() -> tuple[int, int, int, int | None, int | None]:
    svc = get_settings_service()
    max_files = svc.get_int("local_upload_max_files", 10, minimum=1)
    max_file_mb = svc.get_int("local_upload_max_file_mb", 200, minimum=0)
    max_total_mb = svc.get_int("local_upload_max_total_mb", 1024, minimum=0)
    max_file_bytes = max_file_mb * 1024 * 1024 if max_file_mb > 0 else None
    max_total_bytes = max_total_mb * 1024 * 1024 if max_total_mb > 0 else None
    return max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes


def make_thumb(path: Path, mime: str | None) -> str | None:
    if not mime or not mime.startswith("image/"):
        return None
    dest = path.with_name(f"{path.stem}.thumb.webp")
    try:
        max_px = get_settings_service().get_int("thumb_max_px", 512, minimum=16)
        thumbs.image_thumb(path, dest, max_px=max_px)
        return str(dest)
    except Exception as exc:  # noqa: BLE001 - 缩略图失败不应阻塞上传
        log.warning("local_thumb_failed", path=str(path), error=str(exc))
        return None


def cleanup_paths(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


async def save_thread_uploads(
    thread_id: int,
    uploads: list[UploadFile],
    *,
    existing_file_count: int = 0,
    max_total_bytes_limit: int | None = None,
) -> tuple[list[LocalThreadAttachment], list[Path], int]:
    """保存上传文件并返回 (附件行, 已写入路径, 总字节数)。

    失败时清理本次写入的文件；调用方在数据库提交失败后仍需调用
    ``cleanup_paths(saved_paths)`` 清理已返回的路径。
    """
    max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes = limits()
    if existing_file_count + len(uploads) > max_files:
        raise HTTPException(status_code=400, detail=f"最多上传 {max_files} 个附件")
    if max_total_bytes_limit is not None:
        max_total_bytes = (
            max_total_bytes_limit
            if max_total_bytes is None
            else min(max_total_bytes, max_total_bytes_limit)
        )

    saved_paths: list[Path] = []
    rows: list[LocalThreadAttachment] = []
    total = 0
    try:
        root = thread_root(thread_id)
        for index, upload in enumerate(uploads):
            name = sanitize_name(upload.filename, f"attachment-{index + 1}")
            mime = clean_mime(upload.content_type)
            extension = extension_for(name, mime)
            path = root / f"{uuid4().hex}{extension}"
            saved_paths.append(path)
            size = 0
            with path.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if max_file_bytes is not None and size > max_file_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"单个附件不能超过 {max_file_mb}MB",
                        )
                    if max_total_bytes is not None and total > max_total_bytes:
                        detail = (
                            f"附件总大小不能超过 {max_total_mb}MB"
                            if max_total_bytes_limit is None
                            or max_total_bytes == max_total_bytes_limit
                            else "收集链接容量不足"
                        )
                        raise HTTPException(status_code=413, detail=detail)
                    handle.write(chunk)
            if size <= 0:
                raise HTTPException(status_code=400, detail="附件为空")
            thumb_path = await asyncio.to_thread(make_thumb, path, mime)
            if thumb_path:
                saved_paths.append(Path(thumb_path))
            rows.append(
                LocalThreadAttachment(
                    file_name=name,
                    mime=mime,
                    size_bytes=size,
                    storage_path=str(path),
                    thumb_path=thumb_path,
                )
            )
        return rows, saved_paths, total
    except Exception:
        cleanup_paths(saved_paths)
        raise
