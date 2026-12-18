"""本地回复 API：挂在某条消息下的纯本地文本与附件，不写回 Telegram。"""

from __future__ import annotations

import asyncio
import base64
import binascii
import mimetypes
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from vaultpup.access import pending as pending_mod
from vaultpup.config import get_settings
from vaultpup.db.models import (
    LocalAttachment,
    LocalReply,
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    Message,
    ShareLink,
    utcnow,
)
from vaultpup.db.search import search_local_message_ids
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger
from vaultpup.media import thumbs
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])
log = get_logger(__name__)

MAX_TEXT = 10_000
_INLINE_MIME = {
    "image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime", "audio/mpeg", "audio/ogg", "audio/wav",
    "application/pdf",
}


def _attachment_root() -> Path:
    root = get_settings().data_dir / "local" / "attachments"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sanitize_name(value: Any, fallback: str) -> str:
    name = Path(str(value or "")).name.strip()
    name = "".join(ch for ch in name if ch not in "\r\n\t")
    return name[:200] or fallback


def _clean_mime(value: Any) -> str | None:
    mime = str(value or "").strip().lower()[:255]
    if not mime or any(ord(ch) < 32 or ch in " \t;" for ch in mime):
        return None
    if "/" not in mime or mime.startswith("/") or mime.endswith("/"):
        return None
    return mime


def _extension_for(name: str, mime: str | None) -> str:
    suffix = Path(name).suffix.lower()
    if suffix and len(suffix) <= 9 and suffix[1:].isalnum():
        return suffix
    guessed = mimetypes.guess_extension(mime or "") or ""
    if guessed == ".jpe":
        guessed = ".jpg"
    return guessed


def _limits() -> tuple[int, int, int, int | None, int | None]:
    svc = get_settings_service()
    max_files = svc.get_int("local_upload_max_files", 10, minimum=1)
    max_file_mb = svc.get_int("local_upload_max_file_mb", 200, minimum=0)
    max_total_mb = svc.get_int("local_upload_max_total_mb", 1024, minimum=0)
    max_file_bytes = max_file_mb * 1024 * 1024 if max_file_mb > 0 else None
    max_total_bytes = max_total_mb * 1024 * 1024 if max_total_mb > 0 else None
    return max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes


def _persist_reply(message_id: int, text: str, rows: list[LocalAttachment], user: str) -> dict:
    with session_scope() as db:
        reply = LocalReply(
            message_id=message_id,
            author=user or None,
            text=text or None,
            created_at=utcnow(),
            updated_at=utcnow(),
            attachments=rows,
        )
        db.add(reply)
        db.flush()
        result = _reply_dict(reply)
    pending_mod.audit("message.local_reply", actor=user, target=f"message:{message_id}")
    return result


def _serve_name(row: Any, prefix: str) -> str:
    name = _sanitize_name(row.file_name, "")
    if name:
        return name
    extension = mimetypes.guess_extension(str(row.mime or "")) or ""
    if row.mime in (None, "", "application/octet-stream"):
        extension = ""
    if extension == ".jpe":
        extension = ".jpg"
    return f"{prefix}-{row.id}{extension}"


def _make_thumb(path: Path, mime: str | None) -> str | None:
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


def _attachment_dict(row: LocalAttachment) -> dict:
    return {
        "id": row.id,
        "file_name": row.file_name,
        "mime": row.mime,
        "size_bytes": row.size_bytes,
        "url": f"/api/local-attachments/{row.id}",
        "thumb_url": f"/api/local-attachments/{row.id}?thumb=1" if row.thumb_path else None,
    }


def _author_meta(author: str | None) -> dict:
    """本地内容作者身份：单用户模式使用当前账户显示名/头像。"""
    from vaultpup.db import users

    user = users.get_primary()
    if user is None:
        return {
            "author": author,
            "author_user_id": None,
            "author_display_name": author,
            "author_avatar_url": None,
        }
    return {
        "author": author,
        "author_user_id": user.id,
        "author_display_name": user.display_name or user.username,
        "author_avatar_url": users.avatar_url(user),
    }


def _reply_dict(row: LocalReply) -> dict:
    return {
        "id": row.id,
        "message_id": row.message_id,
        **_author_meta(row.author),
        "text": row.text,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "attachments": [_attachment_dict(item) for item in row.attachments],
    }


@router.get("/messages/{message_id}/local-replies")
def list_local_replies(message_id: int) -> dict:
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="消息不存在")
        rows = db.scalars(
            select(LocalReply)
            .options(selectinload(LocalReply.attachments))
            .where(LocalReply.message_id == message_id)
            .order_by(LocalReply.created_at.asc(), LocalReply.id.asc())
        ).all()
        return {"items": [_reply_dict(row) for row in rows]}


@router.get("/local-replies")
def list_local_replies_batch(message_ids: str = "") -> dict:
    ids: list[int] = []
    for raw in str(message_ids or "").split(","):
        raw = raw.strip()
        if raw.isdigit():
            ids.append(int(raw))
    if not ids:
        return {"items": []}
    ids = ids[:200]
    with session_scope() as db:
        rows = db.scalars(
            select(LocalReply)
            .options(selectinload(LocalReply.attachments))
            .where(LocalReply.message_id.in_(ids))
            .order_by(LocalReply.message_id.asc(), LocalReply.created_at.asc(), LocalReply.id.asc())
        ).all()
        return {"items": [_reply_dict(row) for row in rows]}


@router.post("/messages/{message_id}/local-replies")
def create_local_reply(message_id: int, body: dict, user: str = Depends(require_user)) -> dict:
    text = body.get("text")
    if text is not None and not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text 必须是字符串")
    text = (text or "").strip()
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=400, detail="本地回复过长")

    max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes = _limits()

    raw_attachments = body.get("attachments") or []
    if not isinstance(raw_attachments, list):
        raise HTTPException(status_code=400, detail="attachments 必须是数组")
    if len(raw_attachments) > max_files:
        raise HTTPException(status_code=400, detail=f"最多上传 {max_files} 个附件")
    if not text and not raw_attachments:
        raise HTTPException(status_code=400, detail="请输入内容或选择附件")

    decoded: list[dict] = []
    total = 0
    for item in raw_attachments:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="附件格式不正确")
        encoded = str(item.get("data_base64") or "")
        if max_file_bytes is not None and len(encoded) > ((max_file_bytes + 2) // 3) * 4 + 8:
            raise HTTPException(status_code=413, detail=f"单个附件不能超过 {max_file_mb}MB")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(status_code=400, detail="附件数据不合法") from None
        size = len(data)
        if size <= 0:
            raise HTTPException(status_code=400, detail="附件为空")
        if max_file_bytes is not None and size > max_file_bytes:
            raise HTTPException(status_code=413, detail=f"单个附件不能超过 {max_file_mb}MB")
        total += size
        if max_total_bytes is not None and total > max_total_bytes:
            raise HTTPException(status_code=413, detail=f"附件总大小不能超过 {max_total_mb}MB")
        mime = _clean_mime(item.get("mime"))
        name = _sanitize_name(item.get("name"), f"attachment-{len(decoded) + 1}")
        decoded.append({"data": data, "name": name, "mime": mime, "size": size})

    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="消息不存在")

    saved_paths: list[Path] = []
    try:
        rows: list[LocalAttachment] = []
        for item in decoded:
            extension = _extension_for(item["name"], item["mime"])
            path = _attachment_root() / f"{uuid4().hex}{extension}"
            path.write_bytes(item["data"])
            saved_paths.append(path)
            thumb_path = _make_thumb(path, item["mime"])
            if thumb_path:
                saved_paths.append(Path(thumb_path))
            rows.append(
                LocalAttachment(
                    file_name=item["name"],
                    mime=item["mime"],
                    size_bytes=item["size"],
                    storage_path=str(path),
                    thumb_path=thumb_path,
                )
            )
        result = _persist_reply(message_id, text, rows, user)
    except Exception:
        for path in saved_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return result


@router.post("/messages/{message_id}/local-replies/upload")
async def create_local_reply_upload(
    message_id: int,
    text: str = Form(""),
    files: list[UploadFile] | None = File(None),
    user: str = Depends(require_user),
) -> dict:
    text = (text or "").strip()
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=400, detail="本地回复过长")
    uploads = files or []
    max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes = _limits()
    if len(uploads) > max_files:
        raise HTTPException(status_code=400, detail=f"最多上传 {max_files} 个附件")
    if not text and not uploads:
        raise HTTPException(status_code=400, detail="请输入内容或选择附件")

    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="消息不存在")

    saved_paths: list[Path] = []
    rows: list[LocalAttachment] = []
    total = 0
    try:
        for index, upload in enumerate(uploads):
            name = _sanitize_name(upload.filename, f"attachment-{index + 1}")
            mime = _clean_mime(upload.content_type)
            extension = _extension_for(name, mime)
            path = _attachment_root() / f"{uuid4().hex}{extension}"
            saved_paths.append(path)
            size = 0
            with path.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if max_file_bytes is not None and size > max_file_bytes:
                        raise HTTPException(status_code=413, detail=f"单个附件不能超过 {max_file_mb}MB")
                    if max_total_bytes is not None and total > max_total_bytes:
                        raise HTTPException(status_code=413, detail=f"附件总大小不能超过 {max_total_mb}MB")
                    handle.write(chunk)
            if size <= 0:
                raise HTTPException(status_code=400, detail="附件为空")
            thumb_path = await asyncio.to_thread(_make_thumb, path, mime)
            if thumb_path:
                saved_paths.append(Path(thumb_path))
            rows.append(
                LocalAttachment(
                    file_name=name,
                    mime=mime,
                    size_bytes=size,
                    storage_path=str(path),
                    thumb_path=thumb_path,
                )
            )
        return _persist_reply(message_id, text, rows, user)
    except Exception:
        for path in saved_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


@router.delete("/local-replies/{reply_id}")
def delete_local_reply(reply_id: int, user: str = Depends(require_user)) -> dict:
    with session_scope() as db:
        reply = db.scalars(
            select(LocalReply)
            .options(selectinload(LocalReply.attachments))
            .where(LocalReply.id == reply_id)
        ).first()
        if reply is None:
            raise HTTPException(status_code=404, detail="本地回复不存在")
        paths = [item.storage_path for item in reply.attachments]
        paths += [item.thumb_path for item in reply.attachments if item.thumb_path]
        db.delete(reply)
    for raw in paths:
        try:
            Path(raw).unlink(missing_ok=True)
        except OSError:
            pass
    pending_mod.audit("message.local_reply_delete", actor=user, target=f"local_reply:{reply_id}")
    return {"ok": True}


@router.get("/local-attachments/{attachment_id}")
def get_local_attachment(attachment_id: int, thumb: bool = False) -> FileResponse:
    with session_scope() as db:
        row = db.get(LocalAttachment, attachment_id)
        if row is None:
            raise HTTPException(status_code=404, detail="附件不存在")
        path = Path(row.thumb_path or row.storage_path) if thumb and row.thumb_path else Path(row.storage_path)
        root = _attachment_root().resolve()
        try:
            resolved = path.resolve()
            if not resolved.is_file() or not resolved.is_relative_to(root):
                raise HTTPException(status_code=404, detail="附件不存在")
        except OSError:
            raise HTTPException(status_code=404, detail="附件不存在") from None
        mime = "image/webp" if thumb and row.thumb_path else (
            _clean_mime(row.mime)
            or mimetypes.guess_type(str(path))[0]
            or "application/octet-stream"
        )
        return FileResponse(
            resolved,
            media_type=mime,
            filename=_serve_name(row, "vaultpup"),
            content_disposition_type="inline" if mime in _INLINE_MIME else "attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )

# --- 纯本地会话 -------------------------------------------------------------


def _thread_root(thread_id: int) -> Path:
    root = get_settings().data_dir / "local" / "threads" / str(thread_id)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _thread_attachment_dict(row: LocalThreadAttachment) -> dict:
    return {
        "id": row.id,
        "file_name": row.file_name,
        "mime": row.mime,
        "size_bytes": row.size_bytes,
        "url": f"/api/local-thread-attachments/{row.id}",
        "thumb_url": f"/api/local-thread-attachments/{row.id}?thumb=1" if row.thumb_path else None,
    }


def _thread_message_dict(row: LocalThreadMessage) -> dict:
    return {
        "id": row.id,
        "thread_id": row.thread_id,
        "reply_to_id": row.reply_to_id,
        "reply_snapshot": row.reply_snapshot,
        **_author_meta(row.author),
        "text": row.text,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "attachments": [_thread_attachment_dict(item) for item in row.attachments],
    }


def _thread_dict(
    row: LocalThread,
    message_count: int = 0,
    last_message_at=None,
    pref: dict[str, Any] | None = None,
) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "message_count": message_count,
        "last_message_at": last_message_at.isoformat() if last_message_at else None,
        "pinned": bool(pref and pref.get("pinned")),
        "pinned_at": pref.get("pinned_at") if pref else None,
        "sort_order": pref.get("sort_order") if pref else None,
    }


@router.get("/local-threads")
def list_local_threads() -> dict:
    from vaultpup.db.conversation_repo import pref_map, sort_conversations

    prefs = pref_map("local")
    with session_scope() as db:
        rows = db.execute(
            select(
                LocalThread,
                func.count(LocalThreadMessage.id),
                func.max(LocalThreadMessage.created_at),
            )
            .outerjoin(LocalThreadMessage, LocalThreadMessage.thread_id == LocalThread.id)
            .group_by(LocalThread.id)
            .order_by(LocalThread.updated_at.desc(), LocalThread.id.desc())
        ).all()
        items = [
            _thread_dict(thread, int(count or 0), last_at, prefs.get(str(thread.id)))
            for thread, count, last_at in rows
        ]
    return {"items": sort_conversations(items, prefs, kind="local", activity_field="last_message_at")}


@router.post("/local-threads")
def create_local_thread(body: dict, user: str = Depends(require_user)) -> dict:
    title = str(body.get("title") or "").strip()[:120] or "本地会话"
    with session_scope() as db:
        thread = LocalThread(title=title, created_at=utcnow(), updated_at=utcnow())
        db.add(thread)
        db.flush()
        result = _thread_dict(thread)
    pending_mod.audit("local_thread.create", actor=user, target=f"local_thread:{result['id']}")
    return result


@router.patch("/local-threads/{thread_id}")
def update_local_thread(thread_id: int, body: dict, user: str = Depends(require_user)) -> dict:
    title = str(body.get("title") or "").strip()[:120]
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="本地会话不存在")
        thread.title = title
        thread.updated_at = utcnow()
        db.flush()
        from vaultpup.db.conversation_repo import get_pref

        result = _thread_dict(thread, pref=get_pref(db, "local", thread.id))
    pending_mod.audit("local_thread.update", actor=user, target=f"local_thread:{thread_id}")
    return result


@router.delete("/local-threads/{thread_id}")
def delete_local_thread(thread_id: int, user: str = Depends(require_user)) -> dict:
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="本地会话不存在")
        message_ids = list(
            db.scalars(
                select(LocalThreadMessage.id).where(
                    LocalThreadMessage.thread_id == thread_id
                )
            )
        )
        if message_ids:
            db.execute(
                delete(ShareLink).where(
                    ShareLink.scope_type == "local_message",
                    ShareLink.scope_id.in_(message_ids),
                )
            )
        db.delete(thread)
    from vaultpup.db.conversation_repo import remove_pref

    remove_pref("local", thread_id)
    shutil.rmtree(get_settings().data_dir / "local" / "threads" / str(thread_id), ignore_errors=True)
    pending_mod.audit("local_thread.delete", actor=user, target=f"local_thread:{thread_id}")
    return {"ok": True}


@router.get("/local-threads/{thread_id}/messages")
def list_local_thread_messages(
    thread_id: int,
    q: str | None = None,
    limit: int = 200,
    before_id: int | None = None,
) -> dict:
    safe_limit = max(1, min(int(limit), 500))
    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="本地会话不存在")
        keyword = (q or "").strip()
        if keyword:
            ids = search_local_message_ids(keyword, thread_id=thread_id, limit=200)
            if not ids:
                return {"items": [], "has_more": False, "next_cursor": None}
            rows = list(
                db.scalars(
                    select(LocalThreadMessage)
                    .options(selectinload(LocalThreadMessage.attachments))
                    .where(LocalThreadMessage.id.in_(ids))
                    .order_by(LocalThreadMessage.updated_at.desc(), LocalThreadMessage.id.desc())
                    .limit(safe_limit)
                )
            )
            return {
                "items": [_thread_message_dict(row) for row in rows],
                "has_more": False,
                "next_cursor": None,
            }
        stmt = (
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.thread_id == thread_id)
        )
        if before_id is not None:
            if before_id <= 0:
                raise HTTPException(status_code=400, detail="before_id 必须为正整数")
            stmt = stmt.where(LocalThreadMessage.id < before_id)
        rows = list(
            db.scalars(
                stmt.order_by(LocalThreadMessage.created_at.desc(), LocalThreadMessage.id.desc())
                .limit(safe_limit + 1)
            )
        )
        has_more = len(rows) > safe_limit
        rows = rows[:safe_limit]
        rows.reverse()
        next_cursor = rows[0].id if has_more and rows else None
        return {
            "items": [_thread_message_dict(row) for row in rows],
            "has_more": has_more,
            "next_cursor": next_cursor,
        }


@router.get("/local-search")
def search_local_messages(q: str, limit: int = 50) -> dict:
    keyword = (q or "").strip()
    if not keyword:
        return {"items": []}
    limit = max(1, min(200, int(limit or 50)))
    ids = search_local_message_ids(keyword, limit=limit)
    if not ids:
        return {"items": []}
    with session_scope() as db:
        rows = db.execute(
            select(LocalThreadMessage, LocalThread.title)
            .join(LocalThread, LocalThread.id == LocalThreadMessage.thread_id)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id.in_(ids))
            .order_by(LocalThreadMessage.updated_at.desc(), LocalThreadMessage.id.desc())
        ).all()
        return {
            "items": [
                {**_thread_message_dict(message), "thread_title": title}
                for message, title in rows
            ]
        }


@router.post("/local-threads/{thread_id}/messages/upload")
async def create_local_thread_message(
    thread_id: int,
    text: str = Form(""),
    reply_to_id: str | None = Form(None),
    files: list[UploadFile] | None = File(None),
    user: str = Depends(require_user),
) -> dict:
    text = (text or "").strip()
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=400, detail="消息过长")
    uploads = files or []
    max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes = _limits()
    if len(uploads) > max_files:
        raise HTTPException(status_code=400, detail=f"最多上传 {max_files} 个附件")
    if not text and not uploads:
        raise HTTPException(status_code=400, detail="请输入内容或选择附件")

    reply_id: int | None = None
    reply_snapshot: str | None = None
    if reply_to_id:
        try:
            reply_id = int(reply_to_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="引用消息不合法") from None
        with session_scope() as db:
            reply_target = db.get(LocalThreadMessage, reply_id)
            if reply_target is None or reply_target.thread_id != thread_id:
                raise HTTPException(status_code=400, detail="引用消息不存在")
            reply_snapshot = (reply_target.text or "").strip()[:500] or "[附件]"

    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="本地会话不存在")

    saved_paths: list[Path] = []
    rows: list[LocalThreadAttachment] = []
    total = 0
    try:
        root = _thread_root(thread_id)
        for index, upload in enumerate(uploads):
            name = _sanitize_name(upload.filename, f"attachment-{index + 1}")
            mime = _clean_mime(upload.content_type)
            extension = _extension_for(name, mime)
            path = root / f"{uuid4().hex}{extension}"
            saved_paths.append(path)
            size = 0
            with path.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if max_file_bytes is not None and size > max_file_bytes:
                        raise HTTPException(status_code=413, detail=f"单个附件不能超过 {max_file_mb}MB")
                    if max_total_bytes is not None and total > max_total_bytes:
                        raise HTTPException(status_code=413, detail=f"附件总大小不能超过 {max_total_mb}MB")
                    handle.write(chunk)
            if size <= 0:
                raise HTTPException(status_code=400, detail="附件为空")
            thumb_path = await asyncio.to_thread(_make_thumb, path, mime)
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
        with session_scope() as db:
            thread = db.get(LocalThread, thread_id)
            if thread is None:
                raise HTTPException(status_code=404, detail="本地会话不存在")
            message = LocalThreadMessage(
                thread_id=thread_id,
                reply_to_id=reply_id,
                reply_snapshot=reply_snapshot,
                author=user or None,
                text=text or None,
                created_at=utcnow(),
                updated_at=utcnow(),
                attachments=rows,
            )
            thread.updated_at = utcnow()
            db.add(message)
            db.flush()
            result = _thread_message_dict(message)
    except Exception:
        for path in saved_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    pending_mod.audit("local_thread.message", actor=user, target=f"local_thread:{thread_id}")
    return result


@router.patch("/local-messages/{message_id}")
def update_local_thread_message(
    message_id: int,
    body: dict,
    user: str = Depends(require_user),
) -> dict:
    text = body.get("text")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text 必须是字符串")
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=400, detail="消息过长")
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None:
            raise HTTPException(status_code=404, detail="本地消息不存在")
        message.text = text or None
        message.updated_at = utcnow()
        db.flush()
        result = _thread_message_dict(message)
    pending_mod.audit("local_thread.message_update", actor=user, target=f"local_message:{message_id}")
    return result


@router.delete("/local-messages/{message_id}")
def delete_local_thread_message(message_id: int, user: str = Depends(require_user)) -> dict:
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None:
            raise HTTPException(status_code=404, detail="本地消息不存在")
        paths = [item.storage_path for item in message.attachments]
        paths += [item.thumb_path for item in message.attachments if item.thumb_path]
        db.execute(
            delete(ShareLink).where(
                ShareLink.scope_type == "local_message",
                ShareLink.scope_id == message_id,
            )
        )
        db.delete(message)
    for raw in paths:
        try:
            Path(raw).unlink(missing_ok=True)
        except OSError:
            pass
    pending_mod.audit("local_thread.message_delete", actor=user, target=f"local_message:{message_id}")
    return {"ok": True}


@router.post("/local-messages/{message_id}/attachments")
async def add_local_thread_message_attachments(
    message_id: int,
    files: list[UploadFile] | None = File(None),
    user: str = Depends(require_user),
) -> dict:
    uploads = files or []
    if not uploads:
        raise HTTPException(status_code=400, detail="请选择附件")
    max_files, max_file_mb, max_total_mb, max_file_bytes, max_total_bytes = _limits()
    with session_scope() as db:
        message = db.scalars(
            select(LocalThreadMessage)
            .options(selectinload(LocalThreadMessage.attachments))
            .where(LocalThreadMessage.id == message_id)
        ).first()
        if message is None:
            raise HTTPException(status_code=404, detail="本地消息不存在")
        if len(message.attachments) + len(uploads) > max_files:
            raise HTTPException(status_code=400, detail=f"最多上传 {max_files} 个附件")
        thread_id = message.thread_id

    saved_paths: list[Path] = []
    rows: list[LocalThreadAttachment] = []
    total = 0
    try:
        root = _thread_root(thread_id)
        for index, upload in enumerate(uploads):
            name = _sanitize_name(upload.filename, f"attachment-{index + 1}")
            mime = _clean_mime(upload.content_type)
            extension = _extension_for(name, mime)
            path = root / f"{uuid4().hex}{extension}"
            saved_paths.append(path)
            size = 0
            with path.open("wb") as handle:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if max_file_bytes is not None and size > max_file_bytes:
                        raise HTTPException(status_code=413, detail=f"单个附件不能超过 {max_file_mb}MB")
                    if max_total_bytes is not None and total > max_total_bytes:
                        raise HTTPException(status_code=413, detail=f"附件总大小不能超过 {max_total_mb}MB")
                    handle.write(chunk)
            if size <= 0:
                raise HTTPException(status_code=400, detail="附件为空")
            thumb_path = await asyncio.to_thread(_make_thumb, path, mime)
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
        with session_scope() as db:
            message = db.scalars(
                select(LocalThreadMessage)
                .options(selectinload(LocalThreadMessage.attachments))
                .where(LocalThreadMessage.id == message_id)
            ).first()
            if message is None:
                raise HTTPException(status_code=404, detail="本地消息不存在")
            message.attachments.extend(rows)
            message.updated_at = utcnow()
            db.flush()
            result = _thread_message_dict(message)
    except Exception:
        for path in saved_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    pending_mod.audit("local_thread.message_attachments", actor=user, target=f"local_message:{message_id}")
    return result


@router.get("/local-thread-attachments/{attachment_id}")
def get_local_thread_attachment(attachment_id: int, thumb: bool = False) -> FileResponse:
    with session_scope() as db:
        row = db.get(LocalThreadAttachment, attachment_id)
        if row is None:
            raise HTTPException(status_code=404, detail="附件不存在")
        path = Path(row.thumb_path or row.storage_path) if thumb and row.thumb_path else Path(row.storage_path)
        root = (get_settings().data_dir / "local" / "threads").resolve()
        try:
            resolved = path.resolve()
            if not resolved.is_file() or not resolved.is_relative_to(root):
                raise HTTPException(status_code=404, detail="附件不存在")
        except OSError:
            raise HTTPException(status_code=404, detail="附件不存在") from None
        mime = "image/webp" if thumb and row.thumb_path else (
            _clean_mime(row.mime)
            or mimetypes.guess_type(str(path))[0]
            or "application/octet-stream"
        )
        return FileResponse(
            resolved,
            media_type=mime,
            filename=_serve_name(row, "vaultpup"),
            content_disposition_type="inline" if mime in _INLINE_MIME else "attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )

