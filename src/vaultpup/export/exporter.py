"""导出：JSON 全量数据、自包含只读 HTML 与媒体打包 ZIP。"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.orm import selectinload

from vaultpup.config import get_settings
from vaultpup.db.models import (
    Favorite,
    Folder,
    LocalReply,
    LocalThread,
    LocalThreadMessage,
    Media,
    Message,
    MessageFolder,
    MessageTag,
    Note,
    Tag,
)
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)


class ExportError(RuntimeError):
    """导出失败（数据读取或写文件）。"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _media_dict(media: Any) -> dict[str, Any]:
    return {
        "id": media.id,
        "kind": media.kind,
        "status": media.status,
        "mime": media.mime,
        "file_name": media.file_name,
        "size_bytes": media.size_bytes,
        "width": media.width,
        "height": media.height,
        "duration": media.duration,
        "sticker_format": media.sticker_format,
        "sticker_emoji": media.sticker_emoji,
        "has_spoiler": media.has_spoiler,
        "sha256": media.sha256,
        "url": f"/media/{media.id}",
        "thumb_url": f"/media/{media.id}?thumb=1" if media.thumb_path else None,
    }


def _message_dict(
    message: Message,
    *,
    tags: list[str],
    favorite: bool,
    note: str | None,
    folders: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": message.id,
        "account_id": message.account_id,
        "chat": {"tg_chat_id": message.tg_chat_id},
        "tg_message_id": message.tg_message_id,
        "source": message.source,
        "sender": {"id": message.sender_id, "name": message.sender_name},
        "forward": {
            "kind": message.forward_kind,
            "id": message.forward_id,
            "name": message.forward_name,
            "message_id": message.forward_message_id,
        },
        "message_link": message.message_link,
        "content_type": message.content_type,
        "text": message.text,
        "caption": message.caption,
        "entities": message.entities_json or [],
        "caption_entities": message.caption_entities_json or [],
        "quote_text": message.quote_text,
        "media_group_id": message.media_group_id,
        "reply_to_message_id": message.reply_to_message_id,
        "message_thread_id": message.message_thread_id,
        "is_topic_message": message.is_topic_message,
        "date": _iso(message.date),
        "edit_date": _iso(message.edit_date),
        "is_deleted": message.is_deleted,
        "tags": tags,
        "favorite": favorite,
        "note": note,
        "folders": folders or [],
        "media": [_media_dict(m) for m in sorted(message.media, key=lambda x: x.id)],
    }


def _collect(scope: str = "all", ids: list[int] | None = None) -> list[dict[str, Any]]:
    if scope != "all":
        raise ExportError(f"不支持的导出范围: {scope!r}（当前仅支持 'all'）")
    if ids is not None and not ids:
        return []

    try:
        with session_scope() as db:
            tables = set(inspect(db.get_bind()).get_table_names())
            stmt = select(Message).options(selectinload(Message.media))
            if ids is not None:
                stmt = stmt.where(Message.id.in_(ids))
            rows = list(db.scalars(stmt.order_by(Message.date.asc(), Message.id.asc())))

            tag_map: dict[int, list[str]] = {}
            if {"tags", "message_tags"} <= tables:
                pairs = db.execute(
                    select(MessageTag.message_id, Tag.name)
                    .join(Tag, Tag.id == MessageTag.tag_id)
                    .order_by(MessageTag.message_id, Tag.name)
                )
                for message_id, name in pairs:
                    tag_map.setdefault(message_id, []).append(name)

            favorites: set[int] = set()
            if "favorites" in tables:
                favorites = set(db.scalars(select(Favorite.message_id)))

            notes: dict[int, str | None] = {}
            if "notes" in tables:
                for message_id, body in db.execute(select(Note.message_id, Note.body)):
                    notes[message_id] = body

            folder_map: dict[int, list[dict[str, Any]]] = {}
            if {"folders", "message_folders"} <= tables:
                folder_rows = {folder.id: folder for folder in db.scalars(select(Folder))}
                links = db.execute(
                    select(MessageFolder.message_id, MessageFolder.folder_id).order_by(
                        MessageFolder.message_id, MessageFolder.folder_id
                    )
                )
                for message_id, folder_id in links:
                    if folder_id is None:
                        continue
                    folder = folder_rows.get(folder_id)
                    if folder is None:
                        continue
                    path: list[str] = []
                    seen: set[int] = set()
                    current: Any = folder
                    while current is not None and current.id not in seen:
                        seen.add(current.id)
                        path.append(current.name)
                        current = folder_rows.get(current.parent_id)
                    path.reverse()
                    folder_map.setdefault(message_id, []).append(
                        {"id": folder.id, "name": folder.name, "path": path}
                    )

            return [
                _message_dict(
                    message,
                    tags=tag_map.get(message.id, []),
                    favorite=message.id in favorites,
                    note=notes.get(message.id),
                    folders=folder_map.get(message.id, []),
                )
                for message in rows
            ]
    except ExportError:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一转换为清晰异常
        raise ExportError(f"读取导出数据失败: {exc}") from exc


def _write_atomic(dest: Path, text: str) -> Path:
    dest = Path(dest)
    if dest.exists() and dest.is_dir():
        raise ExportError(f"导出目标是一个目录: {dest}")
    tmp: Path | None = None
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, dest)
    except OSError as exc:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        raise ExportError(f"写入导出文件失败: {dest}: {exc}") from exc
    return dest


def _payload(messages: list[dict[str, Any]], scope: str) -> dict[str, Any]:
    return {
        "format": "vaultpup-export",
        "format_version": 1,
        "scope": scope,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "message_count": len(messages),
        "messages": messages,
    }


def export_json_text(scope: str = "all", ids: list[int] | None = None) -> str:
    messages = _collect(scope, ids)
    payload = _payload(messages, scope)
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def export_json(dest: Path, scope: str = "all", ids: list[int] | None = None) -> Path:
    """导出消息（含来源/转发/文本/caption/媒体元数据/时间）+ tags/favorite/note。"""
    text = export_json_text(scope, ids)
    return _write_atomic(Path(dest), text)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _render_packaged_media(media: dict[str, Any], entry: dict[str, Any] | None) -> str:
    target = None
    if entry:
        target = entry.get("blob") or entry.get("thumb")
    parts = [f'<span class="kind">{_esc(media.get("kind"))}</span>']
    if target:
        rel = _esc(target)
        mime = (media.get("mime") or "").lower()
        kind = media.get("kind") or ""
        if target.endswith(".tgs"):
            parts.append(f'<a href="{rel}">贴纸文件 {rel}</a>')
        elif mime.startswith("video/") or kind == "video":
            parts.append(
                f'<video controls preload="none" src="{rel}"></video>'
                f'<a href="{rel}">{rel}</a>'
            )
        elif mime.startswith("audio/") or kind == "audio":
            parts.append(f'<audio controls preload="none" src="{rel}"></audio>')
        else:
            parts.append(f'<img src="{rel}" alt="{_esc(media.get("kind"))}" loading="lazy">')
            parts.append(f'<a href="{rel}">{rel}</a>')
    else:
        parts.append('<span class="placeholder">媒体缺失（未打包）</span>')
    if media.get("mime"):
        parts.append(f'<span class="mime">{_esc(media["mime"])}</span>')
    if media.get("size_bytes") is not None:
        parts.append(f'<span class="size">{_esc(media["size_bytes"])} B</span>')
    return '<li class="media">' + " ".join(parts) + "</li>"


def _render_media(
    media: dict[str, Any], media_paths: dict[int, dict[str, Any]] | None = None
) -> str:
    if media_paths is not None:
        media_id = media.get("id")
        entry = media_paths.get(media_id) if isinstance(media_id, int) else None
        return _render_packaged_media(media, entry)
    parts = [
        f'<span class="kind">{_esc(media.get("kind"))}</span>',
        f'<a href="{_esc(media.get("url"))}">{_esc(media.get("url"))}</a>',
    ]
    if media.get("mime"):
        parts.append(f'<span class="mime">{_esc(media["mime"])}</span>')
    if media.get("size_bytes") is not None:
        parts.append(f'<span class="size">{_esc(media["size_bytes"])} B</span>')
    if media.get("status") != "ready":
        parts.append('<span class="placeholder">媒体占位（尚未就绪）</span>')
    return '<li class="media">' + " ".join(parts) + "</li>"


def _render_message(
    message: dict[str, Any], media_paths: dict[int, dict[str, Any]] | None = None
) -> str:
    lines: list[str] = ['<article class="message">']
    meta = [f'<span class="date">{_esc(message.get("date"))}</span>']
    sender = (message.get("sender") or {}).get("name")
    if sender:
        meta.append(f'<span class="sender">{_esc(sender)}</span>')
    meta.append(f'<span class="type">{_esc(message.get("content_type"))}</span>')
    lines.append('<header>' + " ".join(meta) + "</header>")

    forward = message.get("forward") or {}
    if forward.get("kind") and forward.get("kind") != "none":
        name = forward.get("name") or forward.get("id") or ""
        lines.append(f'<p class="forward">转发自：{_esc(name)}</p>')

    if message.get("text"):
        lines.append(f'<div class="text">{_esc(message["text"])}</div>')
    if message.get("caption"):
        lines.append(f'<div class="caption">{_esc(message["caption"])}</div>')

    media = message.get("media") or []
    if media:
        items = "".join(_render_media(m, media_paths) for m in media)
        lines.append(f'<ul class="media-list">{items}</ul>')
    elif message.get("content_type") not in (None, "text"):
        lines.append('<p class="placeholder">媒体占位（未包含媒体文件）</p>')

    tags = message.get("tags") or []
    extras: list[str] = []
    if tags:
        badges = "".join(f'<span class="tag">{_esc(t)}</span>' for t in tags)
        extras.append(f'<span class="tags">标签：{badges}</span>')
    if message.get("favorite"):
        extras.append('<span class="favorite">★ 收藏</span>')
    if message.get("note"):
        extras.append(f'<span class="note">备注：{_esc(message["note"])}</span>')
    if extras:
        lines.append('<footer>' + " ".join(extras) + "</footer>")

    lines.append("</article>")
    return "\n".join(lines)


def _render_html(
    messages: list[dict[str, Any]],
    scope: str,
    media_paths: dict[int, dict[str, Any]] | None = None,
) -> str:
    exported_at = datetime.now(timezone.utc).isoformat()
    body = "\n".join(_render_message(m, media_paths) for m in messages)
    if not body:
        body = '<p class="empty">没有可导出的消息。</p>'
    if media_paths is None:
        notice = (
            "本文件为只读离线视图。媒体文件未打包进 HTML；若已部署，"
            "可访问 <code>/media/&lt;id&gt;</code> 引用原媒体。"
        )
    else:
        notice = (
            "本文件为只读离线视图，媒体使用相对路径 <code>media/…</code> 引用，"
            "可离线打开；缺失媒体以占位显示。"
        )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VaultPup 导出</title>
<style>
body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 auto; max-width: 860px; padding: 24px; background: #f6f7f9; color: #1f2328; }}
h1 {{ font-size: 1.35rem; margin: 0 0 4px; }}
.meta {{ color: #656d76; font-size: .85rem; margin-bottom: 16px; }}
.notice {{ background: #fff8e1; border: 1px solid #f0d58c; padding: 10px 12px; border-radius: 8px; font-size: .85rem; margin-bottom: 20px; }}
.message {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }}
.message header {{ display: flex; gap: 10px; flex-wrap: wrap; color: #656d76; font-size: .8rem; margin-bottom: 8px; }}
.text, .caption {{ white-space: pre-wrap; word-break: break-word; line-height: 1.5; }}
.caption {{ color: #444; margin-top: 6px; }}
.forward {{ color: #656d76; font-size: .85rem; margin: 0 0 6px; }}
.media-list {{ list-style: none; padding: 0; margin: 8px 0 0; }}
.media {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: .85rem; padding: 6px 8px; background: #f6f8fa; border-radius: 6px; margin-top: 4px; }}
.media a {{ color: #0969da; text-decoration: none; word-break: break-all; }}
.media img, .media video, .media audio {{ max-width: 240px; max-height: 240px; border-radius: 6px; }}
.kind, .mime, .size {{ color: #656d76; }}
.placeholder {{ color: #9a6700; font-size: .82rem; }}
.message footer {{ margin-top: 10px; display: flex; gap: 12px; flex-wrap: wrap; font-size: .82rem; color: #444; }}
.tag {{ display: inline-block; background: #ddf4ff; color: #0969da; border-radius: 999px; padding: 1px 8px; margin-left: 4px; }}
.favorite {{ color: #bf8700; }}
.note {{ color: #57606a; }}
.empty {{ color: #656d76; }}
</style>
</head>
<body>
<h1>VaultPup 导出</h1>
<div class="meta">范围：{_esc(scope)} · 共 {len(messages)} 条 · 导出时间 {_esc(exported_at)}</div>
<div class="notice">{notice}</div>
{body}
</body>
</html>
"""


def export_html_text(scope: str = "all", ids: list[int] | None = None) -> str:
    messages = _collect(scope, ids)
    return _render_html(messages, scope)


def export_html(dest: Path, scope: str = "all", ids: list[int] | None = None) -> Path:
    """导出为自包含只读 HTML；文本/caption 均做 HTML 转义，避免注入。"""
    return _write_atomic(Path(dest), export_html_text(scope, ids))


_MIME_EXTENSIONS: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "application/x-tgsticker": ".tgs",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/json": ".json",
    "text/plain": ".txt",
    "application/octet-stream": ".bin",
}

_SAFE_THUMB_SUFFIXES = {".webp", ".jpg", ".jpeg", ".png", ".gif"}


def _guess_extension(mime: str | None, sticker_format: str | None = None) -> str:
    """由 mime（其次贴纸格式）推断扩展名；未知一律 .bin。"""
    normalized = (mime or "").split(";", 1)[0].strip().lower()
    if normalized in _MIME_EXTENSIONS:
        return _MIME_EXTENSIONS[normalized]
    if sticker_format == "tgs":
        return ".tgs"
    if sticker_format == "webm":
        return ".webm"
    if sticker_format == "static":
        return ".webp"
    return ".bin"


def _thumb_extension(path: Path, mime: str | None) -> str:
    suffix = path.suffix.lower()
    if suffix in _SAFE_THUMB_SUFFIXES:
        return ".jpg" if suffix == ".jpeg" else suffix
    guessed = _guess_extension(mime)
    return guessed if guessed in _SAFE_THUMB_SUFFIXES else ".webp"


def _resolve_media_file(value: str | None, media_dir: Path) -> Path | None:
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = media_dir / path
    try:
        return path if path.is_file() else None
    except OSError:
        return None


def _media_records(media_ids: set[int]) -> dict[int, dict[str, Any]]:
    if not media_ids:
        return {}
    try:
        with session_scope() as db:
            rows = db.scalars(select(Media).where(Media.id.in_(media_ids)))
            return {
                m.id: {
                    "id": m.id,
                    "status": m.status,
                    "mime": m.mime,
                    "kind": m.kind,
                    "sticker_format": m.sticker_format,
                    "blob_path": m.blob_path,
                    "thumb_path": m.thumb_path,
                }
                for m in rows
            }
    except Exception as exc:  # noqa: BLE001 - 统一转换为清晰异常
        raise ExportError(f"读取媒体信息失败: {exc}") from exc


def _write_zip(dest: Path, members: list[tuple[str, bytes | Path | str]]) -> Path:
    dest = Path(dest)
    if dest.exists() and dest.is_dir():
        raise ExportError(f"导出目标是一个目录: {dest}")
    tmp: Path | None = None
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, content in members:
                if isinstance(content, Path):
                    archive.write(content, arcname=name)
                else:
                    archive.writestr(name, content)
        os.replace(tmp, dest)
    except OSError as exc:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise ExportError(f"写入导出压缩包失败: {dest}: {exc}") from exc
    except ExportError:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001 - zip 写入等错误统一处理
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise ExportError(f"生成导出压缩包失败: {dest}: {exc}") from exc
    return dest




def _local_attachment_entry(
    attachment: Any, *, kind: str, owner_id: int, local_root: Path
) -> tuple[dict[str, Any] | None, tuple[str, Path] | None]:
    try:
        path = Path(attachment.storage_path)
        resolved = path.resolve()
        if not resolved.is_file() or not resolved.is_relative_to(local_root):
            return None, None
    except OSError:
        return None, None
    ext = path.suffix if path.suffix and len(path.suffix) <= 16 else ""
    arcname = f"local/{kind}/{owner_id}/{attachment.id}{ext}"
    entry = {
        "file_name": attachment.file_name,
        "mime": attachment.mime,
        "size_bytes": attachment.size_bytes,
        "path": arcname,
    }
    return entry, (arcname, resolved)


def _local_export(
    messages: list[dict[str, Any]], *, include_threads: bool
) -> tuple[dict[str, Any], list[tuple[str, Path]]]:
    settings = get_settings()
    local_root = (settings.data_dir / "local").resolve()
    identities = {
        message["id"]: (
            message.get("chat", {}).get("tg_chat_id"),
            message.get("tg_message_id"),
        )
        for message in messages
        if message.get("id") is not None
    }
    payload: dict[str, Any] = {"replies": [], "threads": []}
    files: list[tuple[str, Path]] = []
    with session_scope() as db:
        replies = []
        if identities:
            replies = list(
                db.scalars(
                    select(LocalReply)
                    .options(selectinload(LocalReply.attachments))
                    .where(
                        LocalReply.message_id.in_(identities),
                        LocalReply.is_deleted.is_(False),
                    )
                    .order_by(LocalReply.id.asc())
                )
            )
        for reply in replies:
            chat_id, tg_id = identities.get(reply.message_id, (None, None))
            if chat_id is None or tg_id is None:
                continue
            attachments = []
            for attachment in reply.attachments:
                entry, file_entry = _local_attachment_entry(
                    attachment, kind="replies", owner_id=reply.id, local_root=local_root
                )
                if entry and file_entry:
                    attachments.append(entry)
                    files.append(file_entry)
            payload["replies"].append(
                {
                    "tg_chat_id": chat_id,
                    "tg_message_id": tg_id,
                    "author": reply.author,
                    "text": reply.text,
                    "created_at": _iso(reply.created_at),
                    "attachments": attachments,
                }
            )

        if include_threads:
            threads = list(
                db.scalars(
                    select(LocalThread)
                    .where(LocalThread.is_deleted.is_(False))
                    .order_by(LocalThread.id.asc())
                )
            )
            for thread in threads:
                rows = list(
                    db.scalars(
                        select(LocalThreadMessage)
                        .options(selectinload(LocalThreadMessage.attachments))
                        .where(
                            LocalThreadMessage.thread_id == thread.id,
                            LocalThreadMessage.is_deleted.is_(False),
                        )
                        .order_by(LocalThreadMessage.id.asc())
                    )
                )
                thread_messages = []
                for row in rows:
                    attachments = []
                    for thread_attachment in row.attachments:
                        entry, file_entry = _local_attachment_entry(
                            thread_attachment,
                            kind="threads",
                            owner_id=row.id,
                            local_root=local_root,
                        )
                        if entry and file_entry:
                            attachments.append(entry)
                            files.append(file_entry)
                    thread_messages.append(
                        {
                            "id": row.id,
                            "reply_to_id": row.reply_to_id,
                            "reply_snapshot": row.reply_snapshot,
                            "author": row.author,
                            "origin": getattr(row, "origin", "local") or "local",
                            "text": row.text,
                            "created_at": _iso(row.created_at),
                            "attachments": attachments,
                        }
                    )
                payload["threads"].append(
                    {
                        "title": thread.title,
                        "created_at": _iso(thread.created_at),
                        "updated_at": _iso(thread.updated_at),
                        "messages": thread_messages,
                    }
                )
    return payload, files


def export_package(dest_zip: Path, scope: str = "all", ids: list[int] | None = None) -> Path:
    """打包导出为 .zip：export.json + 离线 export.html + media/ + manifest.json。

    - 仅复制被消息引用的媒体（blob 优先，thumb 可选）。
    - 成员名由媒体 id + mime 推断的扩展名生成，不使用用户原始文件名。
    - 不存在 / 未就绪的媒体跳过并在 manifest 中计数。
    """
    messages = _collect(scope, ids)
    media_ids = {
        media["id"]
        for message in messages
        for media in (message.get("media") or [])
        if media.get("id") is not None
    }
    records = _media_records(media_ids)
    settings = get_settings()
    media_dir = settings.media_dir

    media_paths: dict[int, dict[str, Any]] = {}
    files: list[tuple[str, Path]] = []
    missing: list[dict[str, Any]] = []
    packaged = 0
    thumbs_packaged = 0
    skipped_not_ready = 0

    for media_id in sorted(media_ids):
        record = records.get(media_id)
        entry: dict[str, Any] = {"blob": None, "thumb": None}
        media_paths[media_id] = entry
        if record is None:
            missing.append({"id": media_id, "reason": "record_missing"})
            continue

        ready = record.get("status") == "ready"
        if not ready:
            skipped_not_ready += 1

        blob = _resolve_media_file(record.get("blob_path"), media_dir) if ready else None
        if blob is not None:
            ext = _guess_extension(record.get("mime"), record.get("sticker_format"))
            arcname = f"media/{media_id}{ext}"
            files.append((arcname, blob))
            entry["blob"] = arcname
            packaged += 1
        else:
            missing.append(
                {
                    "id": media_id,
                    "kind": record.get("kind"),
                    "reason": "file_missing" if ready else "not_ready",
                }
            )

        thumb = _resolve_media_file(record.get("thumb_path"), media_dir) if ready else None
        if thumb is not None:
            ext = _thumb_extension(thumb, record.get("mime"))
            arcname = f"media/{media_id}_thumb{ext}"
            files.append((arcname, thumb))
            entry["thumb"] = arcname
            thumbs_packaged += 1

    payload = _payload(messages, scope)
    local_payload, local_files = _local_export(
        messages, include_threads=ids is None
    )
    exported_at = payload["exported_at"]
    json_text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    html_text = _render_html(messages, scope, media_paths)
    manifest = {
        "format": "vaultpup-export-package",
        "format_version": 1,
        "scope": scope,
        "created_at": exported_at,
        "message_count": len(messages),
        "media_referenced": len(media_ids),
        "media_packaged": packaged,
        "media_missing": len(missing),
        "thumbs_packaged": thumbs_packaged,
        "skipped_not_ready": skipped_not_ready,
        "missing_media": missing,
        "local_replies": len(local_payload["replies"]),
        "local_threads": len(local_payload["threads"]),
        "local_files": len(local_files),
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2, default=str)

    members: list[tuple[str, bytes | Path | str]] = [
        ("manifest.json", manifest_text),
        ("export.json", json_text),
        ("export.html", html_text),
        (
            "local.json",
            json.dumps(local_payload, ensure_ascii=False, indent=2, default=str),
        ),
    ]
    members.extend(files)
    members.extend(local_files)
    return _write_zip(Path(dest_zip), members)


_STICKER_SAFE_EXTENSIONS = {".webp", ".webm", ".tgs", ".gif"}
_STICKER_GIF_SOURCES = {".webp", ".webm", ".tgs"}


def _sticker_extension(mime: str | None, sticker_format: str | None) -> str:
    """贴纸扩展名：仅接受 webp/webm/tgs/gif，未知回退 .bin（成员名仍安全）。"""
    ext = _guess_extension(mime, sticker_format)
    return ext if ext in _STICKER_SAFE_EXTENSIONS else ".bin"


def _sticker_format_label(ext: str, sticker_format: str | None) -> str:
    if sticker_format in {"static", "webm", "tgs"}:
        return sticker_format
    return ext.lstrip(".") or "unknown"


def _ffmpeg_to_gif(src: Path, dest: Path) -> Path:
    """用 ffmpeg 将 WebM/动图 WebP 转 GIF；工具缺失或失败抛异常供上层回退。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg 不可用")
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-loop", "0", str(dest)],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not dest.is_file():
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"ffmpeg 转 GIF 失败: {detail or proc.returncode}")
    return dest


def _tgs_to_gif(src: Path, dest: Path) -> Path:
    """TGS 先由 rlottie 渲染为 WebP，再交给 ffmpeg 转 GIF。"""
    from vaultpup.media import stickers as sticker_media

    dest.parent.mkdir(parents=True, exist_ok=True)
    intermediate = dest.with_name(f"{dest.stem}.tmp.webp")
    try:
        sticker_media.tgs_to_image(src, intermediate, "webp")
        return _ffmpeg_to_gif(intermediate, dest)
    finally:
        intermediate.unlink(missing_ok=True)


def _convert_to_gif(src: Path, dest: Path, *, sticker_format: str | None = None) -> Path:
    """按贴纸格式转 GIF；测试可 monkeypatch 此函数模拟工具成功/缺失。"""
    if sticker_format == "tgs" or src.suffix.lower() == ".tgs":
        return _tgs_to_gif(src, dest)
    return _ffmpeg_to_gif(src, dest)


def _sticker_records() -> list[dict[str, Any]]:
    try:
        with session_scope() as db:
            rows = db.scalars(
                select(Media).where(Media.kind == "sticker").order_by(Media.id.asc())
            )
            return [
                {
                    "id": m.id,
                    "status": m.status,
                    "mime": m.mime,
                    "sticker_format": m.sticker_format,
                    "blob_path": m.blob_path,
                }
                for m in rows
            ]
    except Exception as exc:  # noqa: BLE001 - 统一转换为清晰异常
        raise ExportError(f"读取贴纸信息失败: {exc}") from exc


def export_stickers(dest_zip: Path, *, gif: bool = False) -> Path:
    """批量导出 kind=sticker 且 ready 的贴纸为 ZIP。

    成员：stickers/<media_id>.<ext> + manifest.json。仅使用 media id 与白名单扩展名
    生成成员名，避免原始文件名导致的路径穿越。gif=True 时尽力转 GIF；工具缺失或
    转码失败则回退复制原文件，并在 manifest 的 gif_failed 中记录，不整体失败。
    无贴纸时仍生成含 manifest 的合法 ZIP。
    """
    records = _sticker_records()
    settings = get_settings()
    media_dir = settings.media_dir

    exported = 0
    skipped_not_ready = 0
    missing: list[dict[str, Any]] = []
    format_stats: dict[str, int] = {}
    gif_converted = 0
    gif_failed_items: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="vaultpup-stickers-") as workdir_name:
        workdir = Path(workdir_name)
        members: list[tuple[str, bytes | Path | str]] = []

        for record in records:
            media_id = record["id"]
            if record.get("status") != "ready":
                skipped_not_ready += 1
                continue

            src = _resolve_media_file(record.get("blob_path"), media_dir)
            if src is None:
                missing.append({"id": media_id, "reason": "file_missing"})
                continue

            ext = _sticker_extension(record.get("mime"), record.get("sticker_format"))
            sticker_format = _sticker_format_label(ext, record.get("sticker_format"))

            converted = False
            if gif and ext in _STICKER_GIF_SOURCES:
                gif_path = workdir / f"{media_id}.gif"
                try:
                    _convert_to_gif(src, gif_path, sticker_format=sticker_format)
                    if not gif_path.is_file():
                        raise RuntimeError("未生成 GIF 文件")
                    members.append((f"stickers/{media_id}.gif", gif_path))
                    exported += 1
                    gif_converted += 1
                    format_stats["gif"] = format_stats.get("gif", 0) + 1
                    converted = True
                except Exception as exc:  # noqa: BLE001 - 转码失败回退原文件
                    gif_failed_items.append(
                        {
                            "id": media_id,
                            "sticker_format": sticker_format,
                            "reason": f"{type(exc).__name__}: {exc}",
                        }
                    )

            if converted:
                continue

            members.append((f"stickers/{media_id}{ext}", src))
            exported += 1
            key = ext.lstrip(".") or "unknown"
            format_stats[key] = format_stats.get(key, 0) + 1
            if gif and ext not in _STICKER_GIF_SOURCES:
                gif_failed_items.append(
                    {
                        "id": media_id,
                        "sticker_format": sticker_format,
                        "reason": "unsupported_format",
                    }
                )

        manifest = {
            "format": "vaultpup-sticker-export",
            "format_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "gif_requested": bool(gif),
            "total_stickers": len(records),
            "sticker_count": exported,
            "skipped_not_ready": skipped_not_ready,
            "missing_files": len(missing),
            "missing": missing,
            "format_stats": format_stats,
            "gif_converted": gif_converted,
            "gif_failed": len(gif_failed_items),
            "gif_failed_items": gif_failed_items,
        }
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2, default=str)
        members.insert(0, ("manifest.json", manifest_text))

        return _write_zip(Path(dest_zip), members)
