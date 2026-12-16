"""头像缓存服务：入队、回填、过期刷新，以及 worker 使用的抓取/缩略图流程。"""

from __future__ import annotations

import asyncio
import mimetypes
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, select

from vaultpup.config import get_settings
from vaultpup.db import avatars as repo
from vaultpup.db.models import Chat, Message
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

THUMB_MAX_PX = 128


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _policy_kind_for_chat(chat_type: str | None) -> str:
    if chat_type == "private":
        return "user"
    if chat_type in ("group", "supergroup"):
        return "group"
    if chat_type == "channel":
        return "channel"
    return "chat"


def _allowed(
    kind: str,
    tg_id: int,
    *,
    chat_type: str | None = None,
    is_admin: bool = False,
) -> bool:
    from vaultpup.access.policy import AccessService

    policy_kind = "user" if kind == "user" else _policy_kind_for_chat(chat_type)
    try:
        return (
            AccessService().evaluate(policy_kind, tg_id, is_admin=is_admin)
            == "allow"
        )
    except Exception as exc:  # noqa: BLE001 - 访问策略不可用时宁可跳过
        log.warning("avatar_access_check_failed", kind=kind, tg_id=tg_id, error=str(exc))
        return False


def enqueue(kind: str, tg_id: int, *, refresh: bool = False, priority: int = 110) -> int | None:
    """按 ``avatar:<kind>:<id>`` 去重入队；新鲜 ready 行不重复抓取。"""
    from vaultpup.sync import queue

    if kind not in repo.KINDS:
        raise ValueError(f"未知头像类型: {kind}")
    tg_id = int(tg_id)
    row = repo.get(kind, tg_id)
    if not refresh and repo.is_fresh(row):
        return None

    payload = {"kind": kind, "tg_id": tg_id}
    key = f"avatar:{kind}:{tg_id}"
    if refresh or (row is not None and row.status == "expired"):
        job_id, _state = queue.requeue(
            "avatar", payload, max_attempts=3, dedup_key=key, priority=priority
        )
        return job_id
    return queue.enqueue(
        "avatar", payload, max_attempts=3, dedup_key=key, priority=priority
    )


def enqueue_after_ingest(data: Any, *, is_admin: bool = False) -> None:
    """入库成功后为来源聊天与发送者入队；任何异常都不影响消息入库。"""
    try:
        chat_id = getattr(data, "tg_chat_id", None)
        chat_type = getattr(data, "chat_type", None)
        if chat_id is not None and _allowed(
            "chat", int(chat_id), chat_type=chat_type, is_admin=is_admin
        ):
            enqueue("chat", int(chat_id))
        sender_id = getattr(data, "sender_id", None)
        if sender_id is not None and _allowed(
            "user", int(sender_id), is_admin=is_admin
        ):
            enqueue("user", int(sender_id))
    except Exception as exc:  # noqa: BLE001 - 头像只是增强功能
        log.warning("avatar_enqueue_failed", error=str(exc))


def _chat_type(tg_id: int) -> str | None:
    with session_scope() as db:
        return db.scalar(select(Chat.type).where(Chat.tg_chat_id == int(tg_id)).limit(1))


def backfill_source_chats(limit: int = 500) -> int:
    """为历史归档中已存在的来源聊天补入头像任务（只处理已授权来源）。"""
    with session_scope() as db:
        rows = db.execute(
            select(Message.tg_chat_id, Chat.type)
            .outerjoin(
                Chat,
                and_(
                    Chat.account_id == Message.account_id,
                    Chat.tg_chat_id == Message.tg_chat_id,
                ),
            )
            .where(
                Message.is_deleted.is_(False),
                Message.tg_chat_id.is_not(None),
            )
            .group_by(Message.tg_chat_id, Chat.type)
            .order_by(func.max(Message.date).desc())
            .limit(max(1, int(limit)))
        ).all()

    queued = 0
    for tg_chat_id, chat_type in rows:
        if tg_chat_id is None:
            continue
        if not _allowed("chat", int(tg_chat_id), chat_type=chat_type):
            continue
        try:
            if enqueue("chat", int(tg_chat_id)) is not None:
                queued += 1
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "avatar_backfill_enqueue_failed", tg_id=tg_chat_id, error=str(exc)
            )
    return queued


def refresh_expired(limit: int = 100) -> int:
    """重新抓取已过期的用户头像；聊天头像由回填流程统一处理。"""
    queued = 0
    for row in repo.list_refreshable(limit=limit):
        if row.kind != "user":
            continue
        if not _allowed(row.kind, row.tg_id):
            continue
        try:
            if enqueue(row.kind, row.tg_id, refresh=True) is not None:
                queued += 1
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "avatar_refresh_enqueue_failed", kind=row.kind, tg_id=row.tg_id, error=str(exc)
            )
    return queued


def reconcile() -> dict[str, int]:
    """启动/周期对账：标记过期、回填历史来源、刷新过期用户头像。"""
    expired = repo.expire()
    chats = backfill_source_chats()
    refreshed = refresh_expired()
    result = {"expired": expired, "chats": chats, "refreshed": refreshed}
    if any(result.values()):
        log.info("avatar_reconcile_done", **result)
    return result


def _callable(bot: Any, *names: str):
    for name in names:
        value = getattr(bot, name, None)
        if callable(value):
            return value
    return None


def _photo_from_chat(chat: Any) -> tuple[str, str | None] | None:
    if chat is None:
        return None
    photo = getattr(chat, "photo", None)
    if photo is not None:
        file_id = getattr(photo, "big_file_id", None) or getattr(
            photo, "small_file_id", None
        )
        unique = getattr(photo, "big_file_unique_id", None) or getattr(
            photo, "small_file_unique_id", None
        )
        if file_id:
            return str(file_id), str(unique) if unique else None
    file_id = getattr(chat, "big_file_id", None) or getattr(chat, "small_file_id", None)
    if file_id:
        unique = getattr(chat, "big_file_unique_id", None) or getattr(
            chat, "small_file_unique_id", None
        )
        return str(file_id), str(unique) if unique else None
    return None


async def _user_photo(bot: Any, tg_id: int) -> tuple[str, str | None] | None:
    fetcher = _callable(bot, "get_user_profile_photos", "getUserProfilePhotos")
    if fetcher is None:
        return None
    try:
        result = await fetcher(tg_id, limit=1)
    except TypeError:
        result = await fetcher(tg_id)
    photos = getattr(result, "photos", None) or []
    if not photos:
        return None
    sizes = photos[0] or []
    if not sizes:
        return None
    best = max(
        sizes,
        key=lambda item: (
            int(getattr(item, "file_size", 0) or 0),
            int(getattr(item, "width", 0) or 0) * int(getattr(item, "height", 0) or 0),
        ),
    )
    file_id = getattr(best, "file_id", None)
    if not file_id:
        return None
    unique = getattr(best, "file_unique_id", None)
    return str(file_id), str(unique) if unique else None


async def _resolve_photo(bot: Any, kind: str, tg_id: int) -> tuple[str, str | None] | None:
    if kind == "chat":
        getter = _callable(bot, "get_chat", "getChat")
        chat_error: Exception | None = None
        if getter is not None:
            try:
                photo = _photo_from_chat(await getter(tg_id))
                if photo is not None:
                    return photo
            except Exception as exc:  # noqa: BLE001 - 私聊可回退到用户头像
                chat_error = exc
                log.debug("avatar_get_chat_failed", tg_id=tg_id, error=str(exc))
        if tg_id > 0:
            return await _user_photo(bot, tg_id)
        if chat_error is not None:
            raise chat_error
        return None

    photo = await _user_photo(bot, tg_id)
    if photo is not None:
        return photo
    getter = _callable(bot, "get_chat", "getChat")
    if getter is not None:
        try:
            photo = _photo_from_chat(await getter(tg_id))
            if photo is not None:
                return photo
        except Exception as exc:  # noqa: BLE001
            log.debug("avatar_get_chat_failed", tg_id=tg_id, error=str(exc))
            raise
    return None


async def _download(bot: Any, file_id: str, tmp_dir: Path, name: str) -> Path:
    from vaultpup.media.downloader import download_from_local_path

    file = await bot.get_file(file_id)
    file_path = getattr(file, "file_path", None)
    if file_path:
        local = Path(file_path)
        if local.is_file():
            suffix = local.suffix or ".jpg"
            result = await download_from_local_path(
                file_path, tmp_dir, name=f"{name}{suffix}"
            )
            return result.tmp_path
        suffix = Path(file_path).suffix or ".jpg"
        dest = tmp_dir / f"{name}{suffix}"
        await bot.download_file(file_path, destination=dest)
        return dest

    download = getattr(bot, "download", None)
    if callable(download):
        dest = tmp_dir / f"{name}.jpg"
        await download(file_id, destination=dest)
        return dest
    raise RuntimeError("Bot API 未返回 file_path")


async def process_avatar(kind: str, tg_id: int) -> None:
    """抓取并缓存单个头像；失败记录状态后抛出，交给队列重试。"""
    from vaultpup.media import thumbs

    kind = str(kind)
    tg_id = int(tg_id)
    if kind not in repo.KINDS:
        raise ValueError(f"未知头像类型: {kind}")

    row = repo.get(kind, tg_id)
    if repo.is_fresh(row):
        return

    repo.upsert(kind, tg_id, status="pending", error=None)
    settings = get_settings()
    tmp_dir = settings.media_dir / "tmp"
    dest_dir = settings.media_dir / "avatars"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dest_dir.mkdir(parents=True, exist_ok=True)

    from vaultpup.ingest.bot_ingest import get_bot

    bot = await get_bot()
    if bot is None:
        message = "bot 未就绪（缺少 token）"
        repo.fail(kind, tg_id, message)
        raise RuntimeError(message)

    tmp_path: Path | None = None
    try:
        photo = await _resolve_photo(bot, kind, tg_id)
        if photo is None:
            raise RuntimeError("没有可用头像")
        file_id, file_unique_id = photo
        tmp_path = await _download(
            bot, file_id, tmp_dir, f"avatar_{kind}_{tg_id}"
        )

        suffix = tmp_path.suffix or ".jpg"
        blob = dest_dir / f"{kind}_{tg_id}{suffix}"
        await asyncio.to_thread(shutil.copyfile, tmp_path, blob)
        thumb = await asyncio.to_thread(
            thumbs.image_thumb,
            tmp_path,
            dest_dir / f"{kind}_{tg_id}.webp",
            THUMB_MAX_PX,
        )
        mime = mimetypes.guess_type(str(blob))[0] or "image/jpeg"
        repo.mark_ready(
            kind,
            tg_id,
            file_unique_id=file_unique_id,
            blob_path=str(blob),
            thumb_path=str(thumb),
            mime=mime,
            size=blob.stat().st_size,
        )
        log.info("avatar_ready", kind=kind, tg_id=tg_id, size=blob.stat().st_size)
    except Exception as exc:
        repo.fail(kind, tg_id, str(exc) or exc.__class__.__name__)
        raise
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
