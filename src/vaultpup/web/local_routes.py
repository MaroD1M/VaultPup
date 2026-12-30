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
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from vaultpup.access import pending as pending_mod
from vaultpup.config import get_settings
from vaultpup.db import local_trash as local_trash_repo
from vaultpup.db.models import (
    CollectionLink,
    LocalAttachment,
    LocalReply,
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    Message,
    utcnow,
)
from vaultpup.db.search import search_local_message_ids
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger
from vaultpup.web.auth import require_user
from vaultpup.web.local_storage import MAX_TEXT
from vaultpup.web.local_storage import attachment_root as _attachment_root
from vaultpup.web.local_storage import clean_mime as _clean_mime
from vaultpup.web.local_storage import extension_for as _extension_for
from vaultpup.web.local_storage import limits as _limits
from vaultpup.web.local_storage import make_thumb as _make_thumb
from vaultpup.web.local_storage import sanitize_name as _sanitize_name
from vaultpup.web.local_storage import thread_root as _thread_root

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])
log = get_logger(__name__)

_INLINE_MIME = {
    "image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime", "audio/mpeg", "audio/ogg", "audio/wav",
    "application/pdf",
}


def _notify_local_thread(thread_id: int, message_id: int | None = None) -> None:
    try:
        from vaultpup.web.ws import notify_all

        payload: dict[str, Any] = {"type": "local-thread-message", "thread_id": thread_id}
        if message_id is not None:
            payload["message_id"] = message_id
        notify_all(payload)
    except Exception:  # noqa: BLE001 - 推送失败不影响写入
        pass


def _persist_reply(message_id: int, text: str, rows: list[LocalAttachment], user: str) -> dict:
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="消息不存在")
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


def _attachment_dict(row: LocalAttachment) -> dict:
    return {
        "id": row.id,
        "file_name": row.file_name,
        "mime": row.mime,
        "size_bytes": row.size_bytes,
        "url": f"/api/local-attachments/{row.id}",
        "thumb_url": f"/api/local-attachments/{row.id}?thumb=1" if row.thumb_path else None,
    }


def _author_meta(author: str | None, origin: str = "local") -> dict:
    """本地内容作者身份：本地内容归主账户；收集内容归访客。"""
    from vaultpup.db import users

    if origin == "collection":
        return {
            "author": author,
            "author_user_id": None,
            "author_display_name": author,
            "author_avatar_url": None,
            "origin": "collection",
        }
    user = users.get_primary()
    if user is None:
        return {
            "author": author,
            "author_user_id": None,
            "author_display_name": author,
            "author_avatar_url": None,
            "origin": origin,
        }
    return {
        "author": author,
        "author_user_id": user.id,
        "author_display_name": user.display_name or user.username,
        "author_avatar_url": users.avatar_url(user),
        "origin": origin,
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
            .where(
                LocalReply.message_id == message_id,
                LocalReply.is_deleted.is_(False),
            )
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
            .join(Message, Message.id == LocalReply.message_id)
            .where(
                LocalReply.message_id.in_(ids),
                LocalReply.is_deleted.is_(False),
                Message.is_deleted.is_(False),
            )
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
    result = local_trash_repo.soft_delete_local_reply(reply_id)
    if result is None:
        raise HTTPException(status_code=404, detail="本地回复不存在")
    pending_mod.audit(
        "message.local_reply_delete", actor=user, target=f"local_reply:{reply_id}", detail="soft_delete"
    )
    return {"ok": True, "soft_deleted": True}


@router.post("/local-replies/{reply_id}/restore")
def restore_local_reply(reply_id: int, user: str = Depends(require_user)) -> dict:
    if not local_trash_repo.restore_local_reply(reply_id):
        raise HTTPException(status_code=404, detail="回收站本地回复不存在")
    pending_mod.audit("local_reply.restore", actor=user, target=f"local_reply:{reply_id}")
    return {"ok": True}


@router.delete("/local-replies/{reply_id}/purge")
def purge_local_reply(reply_id: int, user: str = Depends(require_user)) -> dict:
    result = local_trash_repo.purge_local_reply(reply_id)
    if result is None:
        raise HTTPException(status_code=404, detail="回收站本地回复不存在")
    removed = 0
    for raw in result["paths"]:
        target = Path(raw)
        if not target.exists():
            continue
        try:
            target.unlink()
            removed += 1
        except OSError:
            continue
    pending_mod.audit(
        "local_reply.purge", actor=user, target=f"local_reply:{reply_id}", detail=f"files={removed}"
    )
    return {"ok": True, "deleted_files": removed}


@router.get("/local-attachments/{attachment_id}")
def get_local_attachment(attachment_id: int, thumb: bool = False) -> FileResponse:
    with session_scope() as db:
        row = db.get(LocalAttachment, attachment_id)
        if row is None:
            raise HTTPException(status_code=404, detail="附件不存在")
        reply = db.get(LocalReply, row.reply_id)
        message = db.get(Message, reply.message_id) if reply is not None else None
        if (
            reply is None
            or reply.is_deleted
            or message is None
            or message.is_deleted
        ):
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
        **_author_meta(row.author, getattr(row, "origin", "local") or "local"),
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
            .outerjoin(
                LocalThreadMessage,
                (LocalThreadMessage.thread_id == LocalThread.id)
                & (LocalThreadMessage.is_deleted.is_(False)),
            )
            .where(LocalThread.is_deleted.is_(False))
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
        if thread is None or thread.is_deleted:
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
    result = local_trash_repo.soft_delete_local_thread(thread_id)
    if result is None:
        raise HTTPException(status_code=404, detail="本地会话不存在")
    pending_mod.audit(
        "local_thread.delete", actor=user, target=f"local_thread:{thread_id}", detail="soft_delete"
    )
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True, "soft_deleted": True}


@router.post("/local-threads/{thread_id}/restore")
def restore_local_thread(thread_id: int, user: str = Depends(require_user)) -> dict:
    if not local_trash_repo.restore_local_thread(thread_id):
        raise HTTPException(status_code=404, detail="回收站本地会话不存在")
    pending_mod.audit("local_thread.restore", actor=user, target=f"local_thread:{thread_id}")
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True}


@router.delete("/local-threads/{thread_id}/purge")
def purge_local_thread(thread_id: int, user: str = Depends(require_user)) -> dict:
    result = local_trash_repo.purge_local_thread(thread_id)
    if result is None:
        raise HTTPException(status_code=404, detail="回收站本地会话不存在")
    removed = 0
    for raw in result["paths"]:
        target = Path(raw)
        if not target.exists():
            continue
        try:
            target.unlink()
            removed += 1
        except OSError:
            continue
    from vaultpup.db.conversation_repo import remove_pref

    remove_pref("local", thread_id)
    shutil.rmtree(get_settings().data_dir / "local" / "threads" / str(thread_id), ignore_errors=True)
    pending_mod.audit(
        "local_thread.purge",
        actor=user,
        target=f"local_thread:{thread_id}",
        detail=f"files={removed} shares={result['share_links']}",
    )
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True, "deleted_files": removed, "share_links": result["share_links"]}


@router.get("/trash/local")
def list_local_trash(
    limit: int = 200,
    offset: int = 0,
    kind: str | None = None,
    q: str | None = None,
) -> dict:
    return local_trash_repo.query_local_trash(limit=limit, offset=offset, kind=kind, q=q)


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
        if thread is None or thread.is_deleted:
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
                    .where(
                        LocalThreadMessage.id.in_(ids),
                        LocalThreadMessage.is_deleted.is_(False),
                    )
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
            .where(
                LocalThreadMessage.thread_id == thread_id,
                LocalThreadMessage.is_deleted.is_(False),
            )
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
            .where(
                LocalThreadMessage.id.in_(ids),
                LocalThreadMessage.is_deleted.is_(False),
                LocalThread.is_deleted.is_(False),
            )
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
            if (
                reply_target is None
                or reply_target.thread_id != thread_id
                or reply_target.is_deleted
            ):
                raise HTTPException(status_code=400, detail="引用消息不存在")
            reply_snapshot = (reply_target.text or "").strip()[:500] or "[附件]"

    with session_scope() as db:
        thread = db.get(LocalThread, thread_id)
        if thread is None or thread.is_deleted:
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
            if thread is None or thread.is_deleted:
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
    _notify_local_thread(thread_id, result["id"])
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
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="本地消息不存在")
        thread = db.get(LocalThread, message.thread_id)
        if thread is None or thread.is_deleted:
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
        row = db.get(LocalThreadMessage, message_id)
        thread_id = row.thread_id if row is not None else None
    result = local_trash_repo.soft_delete_local_message(message_id)
    if result is None:
        raise HTTPException(status_code=404, detail="本地消息不存在")
    pending_mod.audit(
        "local_thread.message_delete",
        actor=user,
        target=f"local_message:{message_id}",
        detail="soft_delete",
    )
    if thread_id is not None:
        _notify_local_thread(thread_id, message_id)
    return {"ok": True, "soft_deleted": True}


@router.post("/local-messages/{message_id}/restore")
def restore_local_thread_message(message_id: int, user: str = Depends(require_user)) -> dict:
    with session_scope() as db:
        row = db.get(LocalThreadMessage, message_id)
        thread_id = row.thread_id if row is not None else None
    if not local_trash_repo.restore_local_message(message_id):
        raise HTTPException(status_code=404, detail="回收站本地消息不存在")
    pending_mod.audit("local_thread.message_restore", actor=user, target=f"local_message:{message_id}")
    if thread_id is not None:
        _notify_local_thread(thread_id, message_id)
    return {"ok": True}


@router.delete("/local-messages/{message_id}/purge")
def purge_local_thread_message(message_id: int, user: str = Depends(require_user)) -> dict:
    result = local_trash_repo.purge_local_message(message_id)
    if result is None:
        raise HTTPException(status_code=404, detail="回收站本地消息不存在")
    removed = 0
    for raw in result["paths"]:
        target = Path(raw)
        if not target.exists():
            continue
        try:
            target.unlink()
            removed += 1
        except OSError:
            continue
    pending_mod.audit(
        "local_thread.message_purge",
        actor=user,
        target=f"local_message:{message_id}",
        detail=f"files={removed} shares={result['share_links']}",
    )
    return {"ok": True, "deleted_files": removed, "share_links": result["share_links"]}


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
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="本地消息不存在")
        thread = db.get(LocalThread, message.thread_id)
        if thread is None or thread.is_deleted:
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
            if message is None or message.is_deleted:
                raise HTTPException(status_code=404, detail="本地消息不存在")
            thread = db.get(LocalThread, message.thread_id)
            if thread is None or thread.is_deleted:
                raise HTTPException(status_code=404, detail="本地消息不存在")
            message.attachments.extend(rows)
            if getattr(message, "origin", "local") == "collection" and message.collection_token:
                link = db.get(CollectionLink, message.collection_token)
                if link is not None:
                    added_bytes = sum(int(item.size_bytes or 0) for item in rows)
                    link.submitted_bytes = int(link.submitted_bytes or 0) + added_bytes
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
        message = db.get(LocalThreadMessage, row.message_id)
        thread = db.get(LocalThread, message.thread_id) if message is not None else None
        if (
            message is None
            or message.is_deleted
            or thread is None
            or thread.is_deleted
        ):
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

