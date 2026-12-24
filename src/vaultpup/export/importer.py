"""导入：从 ``db export --json`` / ``--package`` 产物恢复消息与媒体。

语义约定
--------
- 只导入到 Bot 账号 ``(kind="bot", telegram_id=0)``；导出文件中的 account_id
  仅作参考，不用于跨账号恢复（避免错误合并到其它账号）。
- 消息按 ``(account, tg_chat_id, tg_message_id)`` 去重；已存在整条消息跳过，
  不覆盖已有消息/媒体/整理信息。
- JSON 导入没有本地媒体文件：媒体元数据仍会导入，状态置为 ``failed``，
  ``error="imported without media"``，明确表示“缺少媒体文件”；若目标库中已存在
  相同 ``sha256`` 的 blob，则直接复用并置为 ``ready``。
- 包导入把 ``media/<id>.<ext>`` 流式复制到内容寻址的 ``media/blobs/<sha256>``；
  ``media/<id>_thumb.<ext>`` 复制到 ``media/thumbs/<sha256><ext>``。缺失文件不阻断
  消息导入，媒体行置为 failed 并计入 ``media_skipped``。
- 每条消息使用 SAVEPOINT：单条坏数据回滚该条并记录到 ``errors``；整批仍在一个事务中，
  提交失败则回滚全部 DB 变更，并清理本次新建的 blob/thumb 文件。
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from vaultpup.config import get_settings
from vaultpup.db.models import (
    Account,
    Favorite,
    Folder,
    LocalAttachment,
    LocalReply,
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
    Media,
    Message,
    MessageFolder,
    MessageTag,
    Note,
    Tag,
    utcnow,
)
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

FORMAT = "vaultpup-export"
FORMAT_VERSION = 1
MISSING_MEDIA_ERROR = "imported without media"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MEDIA_MEMBER_RE = re.compile(r"^media/(\d+)(_thumb)?\.([A-Za-z0-9]{1,16})$")
_EXT_RE = re.compile(r"^\.[A-Za-z0-9]{1,16}$")
_CHUNK = 1 << 20


class ImportError(RuntimeError):
    """导入失败（JSON/包无效或数据库事务失败）。"""


class _DuplicateMessage(Exception):
    def __init__(self, media_count: int) -> None:
        super().__init__("duplicate message")
        self.media_count = media_count


def _empty_stats() -> dict[str, Any]:
    return {
        "messages_imported": 0,
        "messages_skipped": 0,
        "media_imported": 0,
        "media_skipped": 0,
        "local_replies_imported": 0,
        "local_threads_imported": 0,
        "local_messages_imported": 0,
        "local_files_imported": 0,
        "errors": [],
    }


def _coerce_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
    return None


def _as_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _as_list(value: Any) -> list | None:
    return value if isinstance(value, list) else None


def _parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"无效日期: {value!r}") from exc
    else:
        raise ValueError(f"无效日期类型: {type(value).__name__}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_payload(raw: bytes | str, source: str) -> tuple[list[dict], list[Any]]:
    if isinstance(raw, bytes):
        if not raw.strip():
            raise ImportError(f"JSON 为空: {source}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ImportError(f"JSON 不是合法 UTF-8: {source}: {exc}") from exc
    else:
        text = raw
        if not text.strip():
            raise ImportError(f"JSON 为空: {source}")

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ImportError(f"无效 JSON: {source}: {exc}") from exc

    if not isinstance(payload, dict):
        raise ImportError(f"导出 JSON 顶层必须是对象: {source}")
    if payload.get("format") != FORMAT:
        raise ImportError(
            f"不支持的导出格式: {payload.get('format')!r}（期望 {FORMAT!r}）: {source}"
        )
    try:
        version = int(payload.get("format_version") or 0)
    except (TypeError, ValueError) as exc:
        raise ImportError(f"缺少/无效的 format_version: {source}") from exc
    if version != FORMAT_VERSION:
        raise ImportError(
            f"不支持的导出格式版本: {version}（期望 {FORMAT_VERSION}）: {source}"
        )

    messages = payload.get("messages")
    if not isinstance(messages, list):
        raise ImportError(f"导出 JSON 缺少 messages 数组: {source}")
    folders = payload.get("folders")
    if not isinstance(folders, list):
        folders = []
    return messages, folders


def _read_json(path: Path) -> tuple[list[dict], list[Any]]:
    path = Path(path)
    if not path.is_file():
        raise ImportError(f"JSON 文件不存在: {path}")
    try:
        if path.stat().st_size > MAX_EXPORT_JSON_BYTES:
            raise ImportError("JSON 文件过大，拒绝导入")
    except OSError as exc:
        raise ImportError(f"读取 JSON 失败: {path}: {exc}") from exc
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ImportError(f"读取 JSON 失败: {path}: {exc}") from exc
    return _parse_payload(raw, str(path))


def _message_values(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("message 必须是对象")

    chat_raw = raw.get("chat")
    chat: dict[str, Any] = chat_raw if isinstance(chat_raw, dict) else {}
    tg_chat_id = _coerce_int(chat.get("tg_chat_id"))
    if tg_chat_id is None:
        tg_chat_id = _coerce_int(raw.get("tg_chat_id"))
    if tg_chat_id is None:
        raise ValueError("缺少 tg_chat_id")
    tg_message_id = _coerce_int(raw.get("tg_message_id"))
    if tg_message_id is None:
        tg_message_id = _coerce_int(raw.get("message_id"))

    sender_raw = raw.get("sender")
    sender: dict[str, Any] = sender_raw if isinstance(sender_raw, dict) else {}
    forward_raw = raw.get("forward")
    forward: dict[str, Any] = forward_raw if isinstance(forward_raw, dict) else {}

    media = raw.get("media")
    if media is None:
        media = []
    if not isinstance(media, list):
        raise ValueError("media 必须是数组")

    return {
        "tg_chat_id": tg_chat_id,
        "tg_message_id": tg_message_id,
        "source": _as_str(raw.get("source")) or "bot",
        "sender_id": _coerce_int(sender.get("id")) or _coerce_int(raw.get("sender_id")),
        "sender_name": _as_str(sender.get("name")) or _as_str(raw.get("sender_name")),
        "forward_kind": _as_str(forward.get("kind"))
        or _as_str(raw.get("forward_kind"))
        or "none",
        "forward_id": _coerce_int(forward.get("id")) or _coerce_int(raw.get("forward_id")),
        "forward_name": _as_str(forward.get("name"))
        or _as_str(raw.get("forward_name")),
        "forward_message_id": _coerce_int(forward.get("message_id"))
        or _coerce_int(raw.get("forward_message_id")),
        "message_link": _as_str(raw.get("message_link")),
        "content_type": _as_str(raw.get("content_type")) or "text",
        "text": _as_str(raw.get("text")),
        "caption": _as_str(raw.get("caption")),
        "entities_json": _as_list(raw.get("entities")),
        "caption_entities_json": _as_list(raw.get("caption_entities")),
        "quote_text": _as_str(raw.get("quote_text")),
        "media_group_id": (
            str(raw["media_group_id"]) if raw.get("media_group_id") is not None else None
        ),
        "reply_to_message_id": _coerce_int(raw.get("reply_to_message_id")),
        "message_thread_id": _coerce_int(raw.get("message_thread_id")),
        "is_topic_message": bool(raw.get("is_topic_message")),
        "date": _parse_dt(raw.get("date")) or datetime.now(timezone.utc),
        "edit_date": _parse_dt(raw.get("edit_date")),
        "is_deleted": bool(raw.get("is_deleted")),
        "_media": media,
        "_raw": raw,
    }


def _media_values(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("media 项必须是对象")
    return {
        "kind": _as_str(raw.get("kind")) or "document",
        "mime": _as_str(raw.get("mime")),
        "file_name": _as_str(raw.get("file_name")),
        "size_bytes": _coerce_int(raw.get("size_bytes")),
        "width": _coerce_int(raw.get("width")),
        "height": _coerce_int(raw.get("height")),
        "duration": _coerce_int(raw.get("duration")),
        "sticker_format": _as_str(raw.get("sticker_format")),
        "sticker_emoji": _as_str(raw.get("sticker_emoji")),
        "has_spoiler": bool(raw.get("has_spoiler")),
        "sha256": _as_str(raw.get("sha256")),
    }


def _tag_entries(raw: Any) -> list[tuple[str, str | None]]:
    if not isinstance(raw, list):
        return []
    out: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            name = item.get("name")
            color = _as_str(item.get("color"))
        else:
            name = item
            color = None
        if not isinstance(name, str):
            continue
        name = name.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append((name, color.strip() if isinstance(color, str) and color.strip() else None))
    return out


def _folder_entries(raw: dict[str, Any]) -> list[Any]:
    entries: list[Any] = []
    for key in ("folders", "folder"):
        value = raw.get(key)
        if isinstance(value, list):
            entries.extend(value)
        elif value is not None:
            entries.append(value)
    folder_ids = raw.get("folder_ids")
    if isinstance(folder_ids, list):
        entries.extend(folder_ids)
    return entries


class _FolderResolver:
    """把导出中的文件夹 id/名称/路径映射到目标库中的文件夹行。"""

    def __init__(self, db: Session, definitions: list[Any]) -> None:
        self.db = db
        self.defs: dict[int, dict[str, Any]] = {}
        self.memo: dict[int, int | None] = {}
        self.cache: dict[tuple[int | None, str], int] = {}
        self._visiting: set[int] = set()
        for item in definitions:
            if not isinstance(item, dict):
                continue
            old_id = _coerce_int(item.get("id"))
            name = item.get("name")
            if old_id is None or not isinstance(name, str) or not name.strip():
                continue
            self.defs[old_id] = item

    def reset(self) -> None:
        self.memo.clear()
        self.cache.clear()
        self._visiting.clear()

    def ensure_name(self, name: str, parent_id: int | None) -> int:
        name = name.strip()
        key = (parent_id, name)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        folder = self.db.scalar(
            select(Folder).where(Folder.name == name, Folder.parent_id == parent_id)
        )
        if folder is None:
            folder = Folder(name=name, parent_id=parent_id)
            self.db.add(folder)
            self.db.flush()
        self.cache[key] = folder.id
        return folder.id

    def ensure_path(self, path: list[Any]) -> int | None:
        parent: int | None = None
        for name in path:
            if not isinstance(name, str) or not name.strip():
                continue
            parent = self.ensure_name(name, parent)
        return parent

    def ensure_def(self, old_id: int | None) -> int | None:
        if old_id is None or old_id not in self.defs:
            return None
        if old_id in self.memo:
            return self.memo[old_id]
        if old_id in self._visiting:
            return None
        self._visiting.add(old_id)
        try:
            definition = self.defs[old_id]
            parent_id = self.ensure_def(_coerce_int(definition.get("parent_id")))
            name = definition.get("name")
            if not isinstance(name, str) or not name.strip():
                self.memo[old_id] = None
                return None
            folder_id = self.ensure_name(name, parent_id)
            self.memo[old_id] = folder_id
            return folder_id
        finally:
            self._visiting.discard(old_id)

    def ensure_entry(self, entry: Any) -> int | None:
        if entry is None or isinstance(entry, bool):
            return None
        if isinstance(entry, int):
            return self.ensure_def(entry)
        if isinstance(entry, str):
            text = entry.strip()
            if not text:
                return None
            if text.isdigit() and int(text) in self.defs:
                return self.ensure_def(int(text))
            return self.ensure_name(text, None)
        if isinstance(entry, dict):
            path = entry.get("path")
            if isinstance(path, list) and path:
                return self.ensure_path(path)
            old_id = _coerce_int(entry.get("id"))
            if old_id is not None and old_id in self.defs:
                return self.ensure_def(old_id)
            name = entry.get("name")
            if not isinstance(name, str) or not name.strip():
                return self.ensure_def(old_id)
            parent_id = self.ensure_def(_coerce_int(entry.get("parent_id")))
            if parent_id is None:
                parent_name = entry.get("parent_name") or entry.get("parent")
                if isinstance(parent_name, str) and parent_name.strip():
                    parent_id = self.ensure_name(parent_name, None)
            return self.ensure_name(name, parent_id)
        return None


MAX_ARCHIVE_MEMBERS = 100_000
MAX_EXPORT_JSON_BYTES = 64 * 1024 * 1024
MIN_FREE_MARGIN_BYTES = 64 * 1024 * 1024


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _member_suffix(name: str) -> str:
    suffix = PurePosixPath(name).suffix.lower()
    return suffix if _EXT_RE.fullmatch(suffix) else ".webp"


def _stream_member(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    dest_dir: Path,
    *,
    suffix: str = "",
) -> tuple[str, Path, bool]:
    """把 zip 成员流式写入内容寻址目录，返回 (sha256, 目标路径, 是否新建)。"""
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        free = shutil.disk_usage(dest_dir).free
        if max(0, info.file_size) > max(0, free - MIN_FREE_MARGIN_BYTES):
            raise ImportError("磁盘剩余空间不足，无法解压导入包")
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=".import-", dir=str(dest_dir))
    tmp = Path(tmp_name)
    digest_builder = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out, archive.open(info, "r") as src:
            while True:
                chunk = src.read(_CHUNK)
                if not chunk:
                    break
                digest_builder.update(chunk)
                out.write(chunk)
        digest = digest_builder.hexdigest()
        target = dest_dir / f"{digest}{suffix}"
        if target.exists():
            _safe_unlink(tmp)
            return digest, target, False
        os.replace(tmp, target)
        return digest, target, True
    except Exception:
        _safe_unlink(tmp)
        raise


def _safe_zip_name(name: str) -> str | None:
    """规范化 zip 成员名；目录返回 None；绝对路径/盘符/.. 穿越抛错。"""
    normalized = name.replace("\\", "/")
    if not normalized or normalized in (".", "./"):
        return None
    if normalized.startswith("/"):
        raise ImportError(f"不安全的 zip 成员路径（绝对路径）: {name!r}")
    if len(normalized) > 1 and normalized[1] == ":":
        raise ImportError(f"不安全的 zip 成员路径（盘符）: {name!r}")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise ImportError(f"不安全的 zip 成员路径（路径穿越）: {name!r}")
    parts = [part for part in path.parts if part not in ("", ".")]
    if not parts:
        return None
    return "/".join(parts)


def _validated_members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    members: dict[str, zipfile.ZipInfo] = {}
    infos = archive.infolist()
    if len(infos) > MAX_ARCHIVE_MEMBERS:
        raise ImportError(f"导入包成员过多（上限 {MAX_ARCHIVE_MEMBERS}）")
    for info in infos:
        name = _safe_zip_name(info.filename)
        mode = (info.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            raise ImportError(f"压缩包包含不支持的符号链接: {info.filename!r}")
        if name is None or info.is_dir():
            continue
        members[name] = info
    return members


def _import_one(
    db: Session,
    account_id: int,
    raw: Any,
    *,
    resolver: _FolderResolver,
    archive: zipfile.ZipFile | None,
    blob_members: dict[int, zipfile.ZipInfo],
    thumb_members: dict[int, zipfile.ZipInfo],
    blobs_dir: Path,
    thumbs_dir: Path,
    created_paths: set[Path],
) -> dict[str, int]:
    values = _message_values(raw)
    media_items = values.pop("_media")
    source_raw = values.pop("_raw")
    tag_entries = _tag_entries(source_raw.get("tags"))
    favorite = bool(source_raw.get("favorite"))
    note = source_raw.get("note")
    folder_entries = _folder_entries(source_raw)

    existing = db.scalar(
        select(Message.id).where(
            Message.account_id == account_id,
            Message.tg_chat_id == values["tg_chat_id"],
            Message.tg_message_id == values["tg_message_id"],
        )
    )
    if existing is not None:
        raise _DuplicateMessage(len(media_items))

    message = Message(account_id=account_id, **values)
    db.add(message)
    db.flush()

    for name, color in tag_entries:
        tag = db.scalar(select(Tag).where(Tag.name == name))
        if tag is None:
            tag = Tag(name=name, color=color)
            db.add(tag)
            db.flush()
        elif color and not tag.color:
            tag.color = color
        db.add(MessageTag(message_id=message.id, tag_id=tag.id))

    if favorite:
        db.add(Favorite(message_id=message.id))
    if isinstance(note, str) and note.strip():
        db.add(Note(message_id=message.id, body=note))

    seen_folders: set[int] = set()
    for entry in folder_entries:
        folder_id = resolver.ensure_entry(entry)
        if folder_id is None or folder_id in seen_folders:
            continue
        seen_folders.add(folder_id)
        db.add(MessageFolder(message_id=message.id, folder_id=folder_id))

    media_created = 0
    media_skipped = 0
    for item in media_items:
        media_values = _media_values(item)
        orig_id = _coerce_int(item.get("id")) if isinstance(item, dict) else None
        blob: tuple[str, Path] | None = None

        if archive is not None and orig_id is not None:
            info = blob_members.get(orig_id)
            if info is not None:
                digest, path, created = _stream_member(archive, info, blobs_dir)
                if created:
                    created_paths.add(path)
                blob = (digest, path)

        sha = media_values.pop("sha256")
        if blob is None and sha and _SHA256_RE.fullmatch(sha.lower()):
            candidate = blobs_dir / sha.lower()
            if candidate.is_file():
                blob = (sha.lower(), candidate)

        if blob is not None:
            digest, blob_path = blob
            thumb_path: Path | None = None
            if archive is not None and orig_id is not None:
                thumb_info = thumb_members.get(orig_id)
                if thumb_info is not None:
                    _, thumb_path, created = _stream_member(
                        archive,
                        thumb_info,
                        thumbs_dir,
                        suffix=_member_suffix(thumb_info.filename),
                    )
                    if created:
                        created_paths.add(thumb_path)
            db.add(
                Media(
                    message_id=message.id,
                    sha256=digest,
                    blob_path=str(blob_path),
                    thumb_path=str(thumb_path) if thumb_path is not None else None,
                    status="ready",
                    error=None,
                    **media_values,
                )
            )
            media_created += 1
        else:
            db.add(
                Media(
                    message_id=message.id,
                    sha256=sha.lower() if sha else None,
                    blob_path=None,
                    thumb_path=None,
                    status="failed",
                    error=MISSING_MEDIA_ERROR,
                    **media_values,
                )
            )
            media_created += 1
            if archive is not None and (orig_id is None or orig_id not in blob_members):
                media_skipped += 1

    return {"media_created": media_created, "media_skipped": media_skipped}


def _import_messages(
    messages: list[dict],
    *,
    folder_definitions: list[Any],
    archive: zipfile.ZipFile | None = None,
    blob_members: dict[int, zipfile.ZipInfo] | None = None,
    thumb_members: dict[int, zipfile.ZipInfo] | None = None,
    local_members: dict[str, zipfile.ZipInfo] | None = None,
) -> dict[str, Any]:
    stats = _empty_stats()
    settings = get_settings()
    blobs_dir = settings.media_dir / "blobs"
    thumbs_dir = settings.media_dir / "thumbs"
    blobs_dir.mkdir(parents=True, exist_ok=True)
    created_all: set[Path] = set()

    try:
        with session_scope() as db:
            account = db.scalar(
                select(Account).where(Account.kind == "bot", Account.telegram_id == 0)
            )
            if account is None:
                account = Account(kind="bot", telegram_id=0, display_name="Bot")
                db.add(account)
                db.flush()
            account_id = account.id
            resolver = _FolderResolver(db, folder_definitions)

            for index, raw in enumerate(messages):
                local_created: set[Path] = set()
                try:
                    with db.begin_nested():
                        result = _import_one(
                            db,
                            account_id,
                            raw,
                            resolver=resolver,
                            archive=archive,
                            blob_members=blob_members or {},
                            thumb_members=thumb_members or {},
                            blobs_dir=blobs_dir,
                            thumbs_dir=thumbs_dir,
                            created_paths=local_created,
                        )
                except _DuplicateMessage as dup:
                    stats["messages_skipped"] += 1
                    stats["media_skipped"] += dup.media_count
                except Exception as exc:  # noqa: BLE001 - 单条容错，记录后继续
                    resolver.reset()
                    for path in local_created:
                        _safe_unlink(path)
                        created_all.discard(path)
                    stats["errors"].append(
                        f"message[{index}]: {type(exc).__name__}: {exc}"
                    )
                else:
                    created_all.update(local_created)
                    stats["messages_imported"] += 1
                    stats["media_imported"] += result["media_created"]
                    stats["media_skipped"] += result["media_skipped"]
            if archive is not None and local_members is not None:
                _import_local_payload(
                    db, archive, local_members, stats, created_all
                )
    except Exception as exc:  # noqa: BLE001 - 提交失败：清理本次新建文件后抛出
        for path in created_all:
            _safe_unlink(path)
        raise ImportError(f"导入失败（事务已回滚）: {exc}") from exc

    log.info(
        "import_complete",
        messages_imported=stats["messages_imported"],
        messages_skipped=stats["messages_skipped"],
        media_imported=stats["media_imported"],
        media_skipped=stats["media_skipped"],
        errors=len(stats["errors"]),
    )
    return stats


def import_json(path: Path) -> dict[str, Any]:
    """从 ``db export --json`` 产出的 JSON 导入消息与整理信息。"""
    messages, folders = _read_json(path)
    return _import_messages(messages, folder_definitions=folders)




def _parse_local_dt(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return utcnow()


def _local_suffix(path: str, mime: str | None) -> str:
    suffix = Path(path).suffix.lower()
    if suffix and len(suffix) <= 16 and suffix[1:].isalnum():
        return suffix
    guessed = mimetypes.guess_extension(mime or "") or ""
    return ".jpg" if guessed == ".jpe" else guessed


def _copy_local_attachment(
    archive: zipfile.ZipFile,
    members: dict[str, zipfile.ZipInfo],
    meta: dict[str, Any],
    dest_dir: Path,
    *,
    written: list[Path],
    as_thread: bool = False,
) -> LocalAttachment | LocalThreadAttachment | None:
    arcname = str(meta.get("path") or "")
    info = members.get(arcname)
    if info is None or info.is_dir():
        return None
    mime = str(meta.get("mime") or "").strip().lower()[:255] or None
    name = str(meta.get("file_name") or "").strip()[:200] or "attachment"
    suffix = _local_suffix(arcname, mime)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid4().hex}{suffix}"
    try:
        available = max(0, shutil.disk_usage(dest_dir).free - MIN_FREE_MARGIN_BYTES)
    except OSError:
        available = None
    size = 0
    try:
        with archive.open(info) as source, dest.open("wb") as target:
            while chunk := source.read(_CHUNK):
                size += len(chunk)
                if available is not None and size > available:
                    raise ImportError("磁盘剩余空间不足，无法导入本地附件")
                target.write(chunk)
    except ImportError:
        dest.unlink(missing_ok=True)
        raise
    except (OSError, RuntimeError, zipfile.BadZipFile):
        dest.unlink(missing_ok=True)
        return None
    written.append(dest)
    thumb_path = None
    if mime and mime.startswith("image/"):
        thumb_dest = dest.with_name(f"{dest.stem}.thumb.webp")
        try:
            from vaultpup.media import thumbs

            thumbs.image_thumb(dest, thumb_dest, max_px=512)
            written.append(thumb_dest)
            thumb_path = str(thumb_dest)
        except Exception:  # noqa: BLE001 - 缩略图失败不阻断导入
            thumb_dest.unlink(missing_ok=True)
    row_cls = LocalThreadAttachment if as_thread else LocalAttachment
    return row_cls(
        file_name=name,
        mime=mime,
        size_bytes=size,
        storage_path=str(dest),
        thumb_path=thumb_path,
    )


def _same_timestamp(first: datetime | None, second: datetime | None) -> bool:
    if first is None or second is None:
        return False
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    if second.tzinfo is None:
        second = second.replace(tzinfo=timezone.utc)
    return abs((first - second).total_seconds()) < 1.0


def _import_local_payload(
    db: Session,
    archive: zipfile.ZipFile | None,
    members: dict[str, zipfile.ZipInfo],
    stats: dict[str, Any],
    created_paths: set[Path] | None = None,
) -> None:
    info = members.get("local.json")
    if info is None or archive is None:
        return
    if max(0, info.file_size) > MAX_EXPORT_JSON_BYTES:
        raise ImportError("local.json 过大，拒绝导入")
    try:
        payload = json.loads(archive.read(info).decode("utf-8"))
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        stats["errors"].append(f"local.json: {type(exc).__name__}: {exc}")
        return
    if not isinstance(payload, dict):
        return
    settings = get_settings()
    data_dir = settings.data_dir
    written: list[Path] = []
    account = db.scalar(
        select(Account).where(Account.kind == "bot", Account.telegram_id == 0)
    )
    account_id = account.id if account else None
    try:
        for item in payload.get("replies") or []:
            if not isinstance(item, dict) or account_id is None:
                continue
            chat_id = _coerce_int(item.get("tg_chat_id"))
            tg_id = _coerce_int(item.get("tg_message_id"))
            if chat_id is None or tg_id is None:
                continue
            message = db.scalar(
                select(Message).where(
                    Message.account_id == account_id,
                    Message.tg_chat_id == chat_id,
                    Message.tg_message_id == tg_id,
                )
            )
            if message is None:
                continue
            author = _as_str(item.get("author"))
            text = _as_str(item.get("text"))
            created_at = _parse_local_dt(item.get("created_at"))
            duplicate = any(
                _same_timestamp(existing.created_at, created_at)
                for existing in db.scalars(
                    select(LocalReply).where(
                        LocalReply.message_id == message.id,
                        LocalReply.author == author,
                        LocalReply.text == text,
                    )
                )
            )
            if duplicate:
                continue
            attachments = []
            for raw in item.get("attachments") or []:
                if not isinstance(raw, dict):
                    continue
                row = _copy_local_attachment(
                    archive,
                    members,
                    raw,
                    data_dir / "local" / "attachments",
                    written=written,
                )
                if row is not None:
                    attachments.append(row)
                    stats["local_files_imported"] += 1
                    if created_paths is not None:
                        created_paths.add(Path(row.storage_path))
                        if row.thumb_path:
                            created_paths.add(Path(row.thumb_path))
            db.add(
                LocalReply(
                    message_id=message.id,
                    author=author,
                    text=text,
                    created_at=created_at,
                    updated_at=created_at,
                    attachments=attachments,
                )
            )
            stats["local_replies_imported"] += 1

        for item in payload.get("threads") or []:
            if not isinstance(item, dict):
                continue
            title = (_as_str(item.get("title")) or "本地会话")[:120]
            created_at = _parse_local_dt(item.get("created_at"))
            thread = next(
                (
                    existing
                    for existing in db.scalars(
                        select(LocalThread).where(LocalThread.title == title)
                    )
                    if _same_timestamp(existing.created_at, created_at)
                ),
                None,
            )
            if thread is None:
                thread = LocalThread(
                    title=title,
                    created_at=created_at,
                    updated_at=_parse_local_dt(
                        item.get("updated_at") or item.get("created_at")
                    ),
                )
                db.add(thread)
                db.flush()
                stats["local_threads_imported"] += 1
            id_map: dict[int, int] = {}
            for raw in item.get("messages") or []:
                if not isinstance(raw, dict):
                    continue
                old_id = _coerce_int(raw.get("id"))
                reply_old = _coerce_int(raw.get("reply_to_id"))
                author = _as_str(raw.get("author"))
                text = _as_str(raw.get("text"))
                msg_created = _parse_local_dt(raw.get("created_at"))
                existing_message = next(
                    (
                        existing
                        for existing in db.scalars(
                            select(LocalThreadMessage).where(
                                LocalThreadMessage.thread_id == thread.id,
                                LocalThreadMessage.author == author,
                                LocalThreadMessage.text == text,
                            )
                        )
                        if _same_timestamp(existing.created_at, msg_created)
                    ),
                    None,
                )
                if existing_message is not None:
                    if old_id:
                        id_map[old_id] = existing_message.id
                    continue
                attachments = []
                for attachment in raw.get("attachments") or []:
                    if not isinstance(attachment, dict):
                        continue
                    row = _copy_local_attachment(
                        archive,
                        members,
                        attachment,
                        data_dir / "local" / "threads" / str(thread.id),
                        written=written,
                        as_thread=True,
                    )
                    if row is not None:
                        attachments.append(row)
                        stats["local_files_imported"] += 1
                        if created_paths is not None:
                            created_paths.add(Path(row.storage_path))
                            if row.thumb_path:
                                created_paths.add(Path(row.thumb_path))
                origin_value = _as_str(raw.get("origin"))
                thread_message = LocalThreadMessage(
                    thread_id=thread.id,
                    reply_to_id=id_map.get(reply_old) if reply_old else None,
                    reply_snapshot=_as_str(raw.get("reply_snapshot")),
                    author=author,
                    origin="collection" if origin_value == "collection" else "local",
                    text=text,
                    created_at=msg_created,
                    updated_at=_parse_local_dt(
                        raw.get("updated_at") or raw.get("created_at")
                    ),
                    attachments=attachments,
                )
                db.add(thread_message)
                db.flush()
                if old_id:
                    id_map[old_id] = thread_message.id
                stats["local_messages_imported"] += 1
    except Exception as exc:  # noqa: BLE001 - 本地数据导入失败时清理本次文件
        for path in written:
            _safe_unlink(path)
        stats["errors"].append(f"local: {type(exc).__name__}: {exc}")
        raise ImportError(f"本地数据导入失败: {exc}") from exc


def import_package(zip_path: Path) -> dict[str, Any]:
    """从 ``db export --package`` 产出的 ZIP 导入 export.json + media/ 文件。"""
    path = Path(zip_path)
    if not path.is_file():
        raise ImportError(f"导入包不存在: {path}")

    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ImportError(f"无效的导入包: {path}: {exc}") from exc

    with archive:
        members = _validated_members(archive)
        export_info = members.get("export.json")
        if export_info is None:
            raise ImportError(f"导入包缺少 export.json: {path}")
        if max(0, export_info.file_size) > MAX_EXPORT_JSON_BYTES:
            raise ImportError("export.json 过大，拒绝导入")
        try:
            raw = archive.read(export_info)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            raise ImportError(f"读取 export.json 失败: {path}: {exc}") from exc
        messages, folders = _parse_payload(raw, f"{path}:export.json")

        blob_members: dict[int, zipfile.ZipInfo] = {}
        thumb_members: dict[int, zipfile.ZipInfo] = {}
        for name, info in members.items():
            matched = _MEDIA_MEMBER_RE.fullmatch(name)
            if matched is None:
                continue
            media_id = int(matched.group(1))
            if matched.group(2):
                thumb_members[media_id] = info
            else:
                blob_members[media_id] = info

        return _import_messages(
            messages,
            folder_definitions=folders,
            archive=archive,
            blob_members=blob_members,
            thumb_members=thumb_members,
            local_members=members,
        )
