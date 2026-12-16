"""Bot 接入：接收转发/直发，走 Local Bot API，归一化后入库并入队下载。"""

from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from vaultpup.access.rate_limit import RateLimiter, rate_limit_key
from vaultpup.logging import get_logger

log = get_logger(__name__)

COMMAND_RE = re.compile(r"^/[A-Za-z_][A-Za-z0-9_]*(@\w+)?(\s|$)")
GROUP_DELAY = 0.8

_bot: Any = None
_bot_token: str | None = None
_bot_api_base: str | None = None
_task: asyncio.Task | None = None
_account_id: int | None = None
_group_buffers: dict[str, list[Any]] = {}
_group_tasks: dict[str, asyncio.Task] = {}
_rate_limiter = RateLimiter()
_notified_message_ids: OrderedDict[int, None] = OrderedDict()
_RATE_AUDIT_INTERVAL = 60.0
_rate_limit_audit_at: dict[str, float] = {}


async def get_bot() -> Any:
    """按数据库中的 token 构造（缓存）aiogram Bot；Local 失败时可指向官方 API。"""
    global _bot, _bot_token, _bot_api_base
    from vaultpup.settings.botapi_manager import get_manager
    from vaultpup.settings.service import get_settings_service

    creds = get_settings_service().get_bot_credentials()
    token = creds.get("bot_token")
    if not token:
        return None
    manager = get_manager()
    api_base = manager.active_api_base()
    if _bot is not None and _bot_token == token and _bot_api_base == api_base:
        return _bot
    if _bot is not None:
        try:
            await _bot.session.close()
        except Exception:  # noqa: BLE001
            pass
        _bot = None

    from aiogram import Bot
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.client.telegram import TelegramAPIServer

    is_local = not manager.is_official_fallback()
    session = AiohttpSession(api=TelegramAPIServer.from_base(api_base, is_local=is_local))
    _bot = Bot(token=token, session=session)
    _bot_token = token
    _bot_api_base = api_base
    log.info("bot_built", api_base=api_base, mode=manager.mode())
    return _bot


async def close_bot() -> None:
    global _bot, _bot_token, _bot_api_base
    if _bot is not None:
        try:
            await _bot.session.close()
        except Exception:  # noqa: BLE001
            pass
    _bot = None
    _bot_token = None
    _bot_api_base = None


def _default_account_id() -> int:
    global _account_id
    if _account_id is None:
        from vaultpup.db import repository

        _account_id = repository.ensure_account("bot", 0, display_name="Bot")
    return _account_id


def _access_target(message: Any) -> tuple[str, int | None, str | None, str | None]:
    chat = getattr(message, "chat", None)
    ctype = getattr(chat, "type", "private")
    sender = getattr(message, "from_user", None)
    if ctype == "channel":
        return "channel", getattr(chat, "id", None), getattr(chat, "username", None), getattr(chat, "title", None)
    if ctype in ("group", "supergroup"):
        return "group", getattr(chat, "id", None), getattr(chat, "username", None), getattr(chat, "title", None)
    uid = getattr(sender, "id", None) or getattr(chat, "id", None)
    title = getattr(chat, "title", None) or getattr(sender, "full_name", None)
    return "user", uid, getattr(sender, "username", None), title


def _sender_id(message: Any) -> int | None:
    return getattr(getattr(message, "from_user", None), "id", None)


def _is_admin(message: Any) -> bool:
    from vaultpup.settings.service import get_settings_service

    admin_ids = get_settings_service().get_admin_tg_ids()
    return _sender_id(message) in admin_ids


def _is_command(message: Any) -> bool:
    text = getattr(message, "text", None)
    return bool(text and COMMAND_RE.match(text))


_MEDIA_ATTRS = (
    "photo", "video", "animation", "audio", "voice", "video_note", "document", "sticker",
)


def _media_stats(message: Any) -> tuple[str | None, int, int]:
    """返回 (内容类型, 媒体数量, 总字节)，只读取元数据、不触碰文件内容。"""
    content_type: str | None = None
    count = 0
    size = 0
    for attr in _MEDIA_ATTRS:
        value = getattr(message, attr, None)
        if value is None:
            continue
        content_type = attr
        items = value if isinstance(value, (list, tuple)) else [value]
        count += len(items)
        for item in items:
            try:
                size += int(getattr(item, "file_size", 0) or 0)
            except (TypeError, ValueError):
                continue
    if content_type is None:
        if getattr(message, "text", None):
            content_type = "text"
        elif getattr(message, "caption", None):
            content_type = "caption"
    return content_type, count, size


def _event_type(message: Any) -> str:
    if (
        getattr(message, "forward_origin", None)
        or getattr(message, "forward_from", None)
        or getattr(message, "forward_from_chat", None)
    ):
        return "forward"
    _content_type, media_count, _size = _media_stats(message)
    return "media" if media_count else "message"


def _observe_security(
    message: Any, event_type: str = "message", *, command_name: str | None = None
) -> None:
    """记录非授权来源的最小行为元数据；绝不保存正文/媒体/原始 JSON。"""
    try:
        import hashlib

        from vaultpup.access import security

        kind, tg_id, username, title = _access_target(message)
        chat = getattr(message, "chat", None)
        body = getattr(message, "text", None) or getattr(message, "caption", None) or ""
        content_type, media_count, size_bytes = _media_stats(message)
        digest = (
            hashlib.sha256(str(body).encode("utf-8")).hexdigest() if body else None
        )
        security.record_observation(
            kind,
            tg_id,
            tg_user_id=_sender_id(message),
            tg_chat_id=getattr(chat, "id", None),
            username=username,
            display_name=title,
            event_type=event_type,
            command_name=command_name,
            content_type=content_type,
            media_count=media_count,
            size_bytes=size_bytes,
            text_length=len(str(body)) if body else 0,
            content_hash=digest,
        )
    except Exception as exc:  # noqa: BLE001 - 观察失败不影响主流程
        log.warning("security_observe_failed", error=str(exc))


def _retry_after(exc: Exception) -> float | None:
    value = getattr(exc, "retry_after", None)
    if value is None:
        value = getattr(exc.__cause__, "retry_after", None)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def _reply(message: Any, text: str) -> None:
    try:
        await message.answer(text)
    except Exception:  # noqa: BLE001
        pass


def _command_specs(lang: str, *, admin: bool) -> list[tuple[str, str]]:
    if lang == "zh":
        common = [("start", "打开菜单"), ("id", "查看 Telegram ID")]
        extra = [
            ("menu", "管理菜单"),
            ("status", "归档状态"),
            ("recent", "最近归档"),
            ("find", "搜索归档"),
            ("pending", "待审批"),
            ("jobs", "失败任务"),
            ("media", "媒体队列"),
            ("security", "安全观察"),
            ("stats", "归档统计"),
            ("backup", "备份状态"),
            ("rules", "白名单规则"),
            ("allow", "允许来源"),
            ("deny", "拒绝来源"),
            ("mode", "访问模式"),
            ("help", "命令帮助"),
        ]
    else:
        common = [("start", "Open menu"), ("id", "Show Telegram ID")]
        extra = [
            ("menu", "Admin menu"),
            ("status", "Archive status"),
            ("recent", "Recent items"),
            ("find", "Search archive"),
            ("pending", "Pending approvals"),
            ("jobs", "Failed jobs"),
            ("media", "Media queue"),
            ("security", "Security observation"),
            ("stats", "Archive stats"),
            ("backup", "Backup status"),
            ("rules", "Allowlist rules"),
            ("allow", "Allow source"),
            ("deny", "Deny source"),
            ("mode", "Access mode"),
            ("help", "Command help"),
        ]
    return common + extra if admin else common

async def sync_commands(bot: Any | None = None) -> bool:
    """同步 Telegram 命令菜单；默认仅公开 start/id，管理员私聊显示完整命令。"""
    from vaultpup.settings.service import get_settings_service

    bot = bot or await get_bot()
    if bot is None:
        return False
    from aiogram.types import BotCommand, BotCommandScopeChat, MenuButtonCommands

    svc = get_settings_service()
    lang = svc.get_language()
    public = [BotCommand(command=name, description=desc) for name, desc in _command_specs(lang, admin=False)]
    admin = [BotCommand(command=name, description=desc) for name, desc in _command_specs(lang, admin=True)]
    try:
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        except Exception:  # noqa: BLE001 - 某些 Local API 版本不支持菜单按钮
            pass
        await bot.set_my_commands(public)
        for admin_id in svc.get_admin_tg_ids():
            try:
                await bot.set_my_commands(admin, scope=BotCommandScopeChat(chat_id=admin_id))
            except Exception as exc:  # noqa: BLE001 - 单个管理员失败不影响其他范围
                log.warning("bot_commands_admin_failed", admin_id=admin_id, error=str(exc))
        log.info("bot_commands_synced", admin_count=len(svc.get_admin_tg_ids()))
        return True
    except Exception as exc:  # noqa: BLE001 - 菜单同步失败不应阻断轮询
        log.warning("bot_commands_sync_failed", error=str(exc))
        return False


async def refresh_commands() -> bool:
    """Web 侧管理员/语言变更后刷新命令菜单。"""
    return await sync_commands()


def _keyboard_markup(rows: list[list[tuple[str, str]]] | None) -> Any | None:
    if not rows:
        return None
    try:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        return InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
                for row in rows
            ]
        )
    except Exception:  # noqa: BLE001
        return None


_TEXT_LIMIT = 3900


def _fit_text(text: str | None) -> str:
    value = text or ""
    return value if len(value) <= _TEXT_LIMIT else value[: _TEXT_LIMIT - 1] + "…"


async def _send_result(message: Any, result: Any) -> None:
    try:
        await message.answer(
            _fit_text(getattr(result, "text", "")),
            reply_markup=_keyboard_markup(getattr(result, "keyboard", None)),
        )
    except Exception:  # noqa: BLE001
        pass


async def _edit_callback_result(callback: Any, result: Any) -> None:
    msg = getattr(callback, "message", None)
    if msg is None:
        return
    try:
        await msg.edit_text(
            _fit_text(getattr(result, "text", "")),
            reply_markup=_keyboard_markup(getattr(result, "keyboard", None)),
        )
    except Exception:  # noqa: BLE001
        try:
            await msg.edit_reply_markup(reply_markup=_keyboard_markup(getattr(result, "keyboard", None)))
        except Exception:  # noqa: BLE001
            pass


def _notification_text(full: Any, media_count: int, lang: str) -> str:
    """构造归档成功后的管理员通知文案（中/英）。"""
    kind = getattr(full, "forward_kind", None) or "chat"
    if kind == "none":
        kind = "chat"
    name = getattr(full, "forward_name", None)
    chat_id = getattr(full, "tg_chat_id", None)
    source = f"{kind}:{name}" if name else f"{kind}:{chat_id}"
    sender = getattr(full, "sender_name", None) or getattr(full, "sender_id", None)
    body = getattr(full, "text", None) or getattr(full, "caption", None) or ""
    summary = " ".join(str(body).split())
    if len(summary) > 120:
        summary = summary[:117] + "..."
    link = getattr(full, "message_link", None)
    if lang == "zh":
        lines = ["新消息已归档", f"来源: {source}"]
        if sender:
            lines.append(f"发送者: {sender}")
        if summary:
            lines.append(f"摘要: {summary}")
        lines.append(f"媒体: {media_count}")
        if link:
            lines.append(f"链接: {link}")
    else:
        lines = ["New message archived", f"Source: {source}"]
        if sender:
            lines.append(f"Sender: {sender}")
        if summary:
            lines.append(f"Summary: {summary}")
        lines.append(f"Media: {media_count}")
        if link:
            lines.append(f"Link: {link}")
    return "\n".join(lines)


async def _notify_admin_message(full: Any, media_count: int) -> None:
    """归档成功后可选给管理员发一条摘要；best-effort，任何异常都不影响入库。"""
    if full is None:
        return
    msg_id = getattr(full, "id", None)
    if msg_id is not None and msg_id in _notified_message_ids:
        return
    try:
        from vaultpup.settings.service import get_settings_service

        svc = get_settings_service()
        if not svc.get_notify_admin_on_ingest():
            return
        admin_ids = svc.get_admin_tg_ids()
        if not admin_ids:
            return
        bot = await get_bot()
        if bot is None:
            return
        text = _notification_text(full, media_count, svc.get_language())
        delivered = False
        for admin_id in admin_ids:
            try:
                await bot.send_message(admin_id, text)
                delivered = True
            except Exception as exc:  # noqa: BLE001 - 单个管理员失败不影响其他人
                log.warning("notify_admin_one_failed", admin_id=admin_id, error=str(exc))
        if delivered and msg_id is not None:
            _notified_message_ids[msg_id] = None
            while len(_notified_message_ids) > 4096:
                _notified_message_ids.popitem(last=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("notify_admin_failed", error=str(exc), message_id=msg_id)




def _enforce_rate_limit(message: Any) -> dict | None:
    """按发送者/聊天做每分钟入库计数；超限写审计并返回丢弃结果。"""
    from vaultpup.access import pending as pending_mod
    from vaultpup.settings.service import get_settings_service

    kind, tg_id, username, title = _access_target(message)
    key = rate_limit_key(kind, tg_id, _sender_id(message))
    limit = get_settings_service().get_ingest_rate_per_min()
    if _rate_limiter.allow(key, limit):
        return None
    now = time.monotonic()
    last = _rate_limit_audit_at.get(key)
    if last is None or now - last >= _RATE_AUDIT_INTERVAL:
        _rate_limit_audit_at[key] = now
        pending_mod.audit(
            "ingest.rate_limited",
            actor=str(_sender_id(message) or tg_id or ""),
            target=f"{kind}:{tg_id}",
            detail=f"limit={limit}/min key={key}",
        )
        log.warning("ingest_rate_limited", key=key, limit=limit, kind=kind, tg_id=tg_id)
    return {"decision": "rate_limited"}


async def _notify_admin_pending(
    message: Any, pending_id: int, *, kind: str, tg_id: int | None,
    username: str | None, title: str, lang: str,
) -> None:
    """尽力给管理员发送带内联审批按钮的通知；任何异常都不影响入库。"""
    try:
        from vaultpup.settings.service import get_settings_service

        admin_ids = get_settings_service().get_admin_tg_ids()
        if not admin_ids:
            return
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        from vaultpup.access.commands import APPROVE_PREFIX, DENY_PREFIX

        markup = InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="允许" if lang == "zh" else "Allow",
                    callback_data=f"{APPROVE_PREFIX}{pending_id}",
                ),
                InlineKeyboardButton(
                    text="拒绝" if lang == "zh" else "Deny",
                    callback_data=f"{DENY_PREFIX}{pending_id}",
                ),
            ]]
        )
        label = f"{kind}:{tg_id}" if tg_id is not None else f"{kind}:@{username}"
        if title:
            label += f" ({title})"
        if lang == "zh":
            text = f"新的待审批来源\n{label}\n请选择允许或拒绝。"
        else:
            text = f"New pending source\n{label}\nPlease allow or deny."
        bot = await get_bot()
        if bot is None:
            return
        for admin_id in admin_ids:
            try:
                await bot.send_message(admin_id, text, reply_markup=markup)
            except Exception as exc:  # noqa: BLE001
                log.warning("pending_notify_one_failed", admin_id=admin_id, error=str(exc))
    except Exception as exc:  # noqa: BLE001
        log.warning("pending_notify_failed", error=str(exc), pending_id=pending_id)


async def _check_access(message: Any, *, reply: bool = True) -> dict:
    from vaultpup.access import pending as pending_mod
    from vaultpup.access.policy import AccessService
    from vaultpup.settings.service import get_settings_service

    kind, tg_id, username, title = _access_target(message)
    decision = AccessService().evaluate(
        kind, tg_id, is_admin=_is_admin(message), username=username
    )

    if decision == "deny":
        _observe_security(message, _event_type(message))
        log.info("ingest_denied", kind=kind, tg_id=tg_id)
        return {"decision": "deny"}

    if decision == "pending":
        _observe_security(message, _event_type(message))
        pid, created = pending_mod.observe_ex(
            kind, tg_id, username=username, title=title,
            sample_message_id=getattr(message, "message_id", None),
        )
        lang = get_settings_service().get_language()
        if reply:
            await _reply(
                message,
                "该来源尚未授权，已提交审批。" if lang == "zh" else
                "This source is not approved yet; a request was submitted.",
            )
        if created:
            await _notify_admin_pending(
                message, pid, kind=kind, tg_id=tg_id,
                username=username, title=title or "", lang=lang,
            )
        log.info("ingest_pending", kind=kind, tg_id=tg_id, pending_id=pid)
        return {"decision": "pending", "pending_id": pid}

    return {"decision": "allow"}


async def _archive(data: Any) -> tuple[int, int, Any]:
    from vaultpup.db import repository
    from vaultpup.sync import queue
    from vaultpup.web.serialize import message_dict
    from vaultpup.web.ws import get_hub

    msg_id = repository.upsert_message(data)
    media_rows = repository.media_for_message(msg_id)
    for media in media_rows:
        if not media.telegram_file_id:
            repository.mark_media_failed(
                media.id, "缺少 Telegram 文件标识，无法下载"
            )
            log.warning(
                "media_without_file_id", media_id=media.id, kind=media.kind
            )
            continue
        queue.enqueue(
            "download",
            {
                "media_id": media.id,
                "source": "bot",
                "file_id": media.telegram_file_id,
                "file_unique_id": media.telegram_file_unique_id,
                "kind": media.kind,
                "sticker_format": media.sticker_format,
                "chat_id": getattr(data, "tg_chat_id", None),
                "message_id": msg_id,
            },
            dedup_key=f"download:{media.id}",
            priority=queue.media_priority(media.kind, media.size_bytes),
        )

    full = repository.get_message(msg_id)
    if full is not None:
        await get_hub().broadcast({"type": "message", "item": message_dict(full)})
    return msg_id, len(media_rows), full


def _entity_custom_emoji_id(entity: Any) -> str | None:
    if isinstance(entity, dict):
        value = entity.get("custom_emoji_id")
    else:
        value = getattr(entity, "custom_emoji_id", None)
    return str(value) if value else None


def _custom_emoji_ids(data: Any) -> list[str]:
    """从正文/说明实体中提取去重后的 custom_emoji_id，保持出现顺序。"""
    ids: list[str] = []
    seen: set[str] = set()
    for attr in ("entities", "caption_entities"):
        for entity in getattr(data, attr, None) or []:
            cid = _entity_custom_emoji_id(entity)
            if cid and cid not in seen:
                seen.add(cid)
                ids.append(cid)
    return ids


def _enqueue_custom_emojis(data: Any) -> None:
    from vaultpup.db import custom_emojis
    from vaultpup.sync import queue

    for cid in _custom_emoji_ids(data):
        custom_emojis.ensure_job(cid)
        queue.enqueue(
            "custom_emoji",
            {"custom_emoji_id": cid},
            dedup_key=f"custom_emoji:{cid}",
        )


def _enqueue_avatars(data: Any, *, is_admin: bool = False) -> None:
    try:
        from vaultpup.media import avatars as avatar_service

        avatar_service.enqueue_after_ingest(data, is_admin=is_admin)
    except Exception as exc:  # noqa: BLE001 - 头像抓取不能影响入库
        log.warning("avatar_enqueue_failed", error=str(exc))


async def process_message(message: Any, *, account_id: int | None = None) -> dict:
    """处理一条单条消息：访问控制 → 归一化 → 入库 → 入队下载 → 广播。"""
    from vaultpup.ingest.normalize import from_aiogram

    limited = _enforce_rate_limit(message)
    if limited is not None:
        return limited

    check = await _check_access(message)
    if check["decision"] != "allow":
        return check

    account = account_id or _default_account_id()
    data = from_aiogram(message, account_id=account, source="forward")
    if data.content_type == "text" and not (data.text or data.caption) and not data.media:
        log.info("ingest_ignored_type", chat=getattr(getattr(message, "chat", None), "type", None))
        return {"decision": "ignored"}

    msg_id, media_count, full = await _archive(data)
    _enqueue_custom_emojis(data)
    _enqueue_avatars(data, is_admin=_is_admin(message))
    log.info("ingest_stored", message_id=msg_id, media=media_count)
    await _notify_admin_message(full, media_count)
    return {"decision": "allow", "message_id": msg_id, "media": media_count}


async def process_media_group(messages: list[Any], *, account_id: int | None = None) -> dict:
    """把同一 media_group 的多条消息合并为一条多媒体消息入库。"""
    from vaultpup.ingest.normalize import from_aiogram

    messages = sorted(messages, key=lambda m: getattr(m, "message_id", 0) or 0)
    if not messages:
        return {"decision": "ignored"}

    limited = _enforce_rate_limit(messages[0])
    if limited is not None:
        return limited

    check = await _check_access(messages[0])
    if check["decision"] != "allow":
        return check

    account = account_id or _default_account_id()
    base = from_aiogram(messages[0], account_id=account, source="forward")
    for extra_msg in messages[1:]:
        extra = from_aiogram(extra_msg, account_id=account, source="forward")
        base.media.extend(extra.media)
        if not base.caption and extra.caption:
            base.caption = extra.caption
            base.caption_entities = extra.caption_entities
        if not base.text and extra.text:
            base.text = extra.text
            base.entities = extra.entities
        if base.reply_to_message_id is None and extra.reply_to_message_id is not None:
            base.reply_to_message_id = extra.reply_to_message_id
            base.quote_text = extra.quote_text

    base.media_group_id = base.media_group_id or str(
        getattr(messages[0], "media_group_id", "") or ""
    ) or None

    msg_id, media_count, full = await _archive(base)
    _enqueue_custom_emojis(base)
    _enqueue_avatars(base, is_admin=_is_admin(messages[0]))
    log.info("ingest_album_stored", message_id=msg_id, media=media_count, parts=len(messages))
    await _notify_admin_message(full, media_count)
    return {"decision": "allow", "message_id": msg_id, "media": media_count, "parts": len(messages)}


async def process_edit(message: Any, *, account_id: int | None = None) -> dict:
    """应用编辑更新（不新增消息、不重复入队下载）。"""
    from vaultpup.db import repository
    from vaultpup.ingest.normalize import from_aiogram
    from vaultpup.web.serialize import message_dict
    from vaultpup.web.ws import get_hub

    if _is_command(message):
        return {"decision": "ignored"}

    limited = _enforce_rate_limit(message)
    if limited is not None:
        return limited

    check = await _check_access(message, reply=False)
    if check["decision"] != "allow":
        return check

    account = account_id or _default_account_id()
    data = from_aiogram(message, account_id=account, source="forward")
    if data.content_type == "text" and not (data.text or data.caption) and not data.media:
        return {"decision": "ignored"}

    msg_id = repository.update_message_content(data)
    if msg_id is None:
        log.info("edit_unknown_ignored", message_id=getattr(message, "message_id", None))
        return {"decision": "ignored"}

    full = repository.get_message(msg_id)
    if full is not None:
        await get_hub().broadcast({"type": "message", "item": message_dict(full)})
    log.info("message_edited", message_id=msg_id)
    return {"decision": "edited", "message_id": msg_id}


async def _handle_command(message: Any) -> None:
    """处理私聊命令；群聊一律不回复。"""
    from vaultpup.access.commands import execute_admin_command
    from vaultpup.settings.service import get_settings_service

    chat = getattr(message, "chat", None)
    if getattr(chat, "type", "private") != "private":
        return
    svc = get_settings_service()
    lang = svc.get_language()
    text = (getattr(message, "text", None) or "").strip()
    name = text[1:].split()[0].split("@", 1)[0].lower() if text else ""
    is_admin = _is_admin(message)
    sender_id = _sender_id(message)

    if not is_admin and name:
        _observe_security(
            message,
            "start" if name == "start" else "command",
            command_name=name,
        )

    if name == "id":
        chat_id = getattr(chat, "id", None)
        await _reply(
            message,
            f"Telegram ID: {sender_id}\nChat ID: {chat_id}",
        )
        return

    if name == "start":
        if is_admin:
            result = execute_admin_command(
                "/menu", actor=sender_id, is_admin=True, lang=lang
            )
            if result is not None:
                await _send_result(message, result)
            await sync_commands()
        elif not svc.get_admin_tg_ids():
            await _reply(
                message,
                "请在 Web「设置 → 访问控制」绑定管理员 Telegram ID。发送 /id 可查看你的 ID。"
                if lang == "zh" else
                "Bind an admin Telegram ID in Web Settings → Access. Send /id to see your ID.",
            )
        else:
            await _reply(
                message,
                "该 bot 为私有归档服务。发送 /id 可查看你的 Telegram ID。"
                if lang == "zh" else
                "This is a private archive bot. Send /id to see your Telegram ID.",
            )
        return

    result = execute_admin_command(
        text, actor=sender_id, is_admin=is_admin, lang=lang
    )
    if result is not None:
        await _send_result(message, result)


async def _answer_callback(callback: Any, text: str | None = None) -> None:
    try:
        if text:
            await callback.answer(text)
        else:
            await callback.answer()
    except Exception:  # noqa: BLE001
        pass


async def _on_callback(callback: Any) -> None:
    """处理管理员内联回调：审批、菜单、失败任务重试。"""
    try:
        from vaultpup.access import pending as pending_mod
        from vaultpup.access.commands import (
            execute_admin_command,
            parse_approval_callback,
            parse_backup_callback,
            parse_job_retry_callback,
            parse_menu_callback,
        )
        from vaultpup.settings.service import get_settings_service

        svc = get_settings_service()
        lang = svc.get_language()
        admin_ids = svc.get_admin_tg_ids()
        clicker = getattr(getattr(callback, "from_user", None), "id", None)
        if clicker not in admin_ids:
            await _answer_callback(callback, "无权限。" if lang == "zh" else "Not authorized.")
            return

        data = getattr(callback, "data", "") or ""
        actor = str(clicker)
        parsed = parse_approval_callback(data)
        if parsed is not None:
            action, pending_id = parsed
            if action == "approve":
                ok = pending_mod.approve(pending_id, actor=actor)
            else:
                ok = pending_mod.deny(pending_id, actor=actor)

            if ok:
                answer_text = (
                    ("已允许。" if action == "approve" else "已拒绝。")
                    if lang == "zh" else
                    ("Approved." if action == "approve" else "Denied.")
                )
            else:
                answer_text = (
                    "该请求已处理或不存在。"
                    if lang == "zh" else
                    "Request already handled or missing."
                )
            await _answer_callback(callback)

            msg = getattr(callback, "message", None)
            if msg is not None:
                original = getattr(msg, "text", None)
                new_text = f"{original}\n\n{answer_text}" if original else answer_text
                try:
                    await msg.edit_text(new_text, reply_markup=None)
                except Exception:  # noqa: BLE001
                    try:
                        await msg.edit_reply_markup(reply_markup=None)
                    except Exception:  # noqa: BLE001
                        pass
            return

        backup_action = parse_backup_callback(data)
        if backup_action is not None:
            base = execute_admin_command(
                "/backup", actor=clicker, is_admin=True, lang=lang
            )
            if backup_action == "cancel":
                await _answer_callback(callback)
                if base is not None:
                    base.text = (
                        ("已取消创建备份。\n\n" if lang == "zh" else "Backup cancelled.\n\n")
                        + base.text
                    )
                    await _edit_callback_result(callback, base)
                return

            await _answer_callback(
                callback, "开始创建备份…" if lang == "zh" else "Creating backup…"
            )
            try:
                from vaultpup.access import pending as audit_mod
                from vaultpup.export.backup import create_backup
                from vaultpup.settings.service import get_settings_service as _get_svc

                service = _get_svc()
                stored_passphrase = (
                    service.get_secret("backup_passphrase") or ""
                ).strip()
                if stored_passphrase:
                    path = await asyncio.to_thread(
                        create_backup, passphrase=stored_passphrase
                    )
                else:
                    path = await asyncio.to_thread(create_backup)
                service.set_state(
                    "last_backup_at", datetime.now(timezone.utc).isoformat()
                )
                service.set_state("last_backup_error", "")
                size = path.stat().st_size if path.is_file() else 0
                audit_mod.audit(
                    "backup.create", actor=actor, target="backup",
                    detail=f"source=bot name={path.name} size={size}",
                )
                prefix = (
                    f"✅ 备份完成：{path.name}（{size / 1024 / 1024:.1f} MB）"
                    if lang == "zh"
                    else f"✅ Backup created: {path.name} ({size / 1024 / 1024:.1f} MB)"
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("backup_bot_create_failed", error=str(exc))
                try:
                    from vaultpup.access import pending as audit_mod
                    from vaultpup.settings.service import get_settings_service as _get_svc

                    _get_svc().set_state("last_backup_error", str(exc))
                    audit_mod.audit(
                        "backup.create_failed", actor=actor, target="backup",
                        detail=f"source=bot error={str(exc)[:500]}",
                    )
                except Exception:  # noqa: BLE001
                    pass
                prefix = (
                    f"❌ 备份失败：{str(exc)[:300]}"
                    if lang == "zh"
                    else f"❌ Backup failed: {str(exc)[:300]}"
                )
            result = execute_admin_command(
                "/backup", actor=clicker, is_admin=True, lang=lang
            )
            if result is not None:
                result.text = prefix + "\n\n" + result.text
                await _edit_callback_result(callback, result)
            return

        menu_action = parse_menu_callback(data)
        if menu_action is not None:
            command = "/menu" if menu_action == "menu" else f"/{menu_action}"
            command_result = execute_admin_command(
                command, actor=clicker, is_admin=True, lang=lang
            )
            if command_result is not None:
                await _answer_callback(callback)
                await _edit_callback_result(callback, command_result)
            return

        job_id = parse_job_retry_callback(data)
        if job_id is not None:
            from vaultpup.sync import queue

            ok = queue.retry(job_id)
            await _answer_callback(
                callback,
                ("已重试。" if lang == "zh" else "Retry queued.")
                if ok else
                ("任务不存在。" if lang == "zh" else "Job not found."),
            )
            jobs_result = execute_admin_command(
                "/jobs", actor=clicker, is_admin=True, lang=lang
            )
            if jobs_result is not None:
                await _edit_callback_result(callback, jobs_result)
            return

        await _answer_callback(callback, "无效操作。" if lang == "zh" else "Invalid action.")
    except Exception as exc:  # noqa: BLE001
        log.warning("callback_failed", error=str(exc))


async def _process_with_retry(func, message: Any) -> None:
    for attempt in range(2):
        try:
            await func(message)
            return
        except Exception as exc:  # noqa: BLE001
            delay = _retry_after(exc)
            if delay is not None and attempt == 0:
                log.warning("ingest_retry_after", delay=delay)
                await asyncio.sleep(min(delay, 30))
                continue
            log.warning("ingest_failed", error=str(exc))
            return


def _buffer_group(group_id: str, message: Any) -> None:
    _group_buffers.setdefault(group_id, []).append(message)
    task = _group_tasks.get(group_id)
    if task is None or task.done():
        _group_tasks[group_id] = asyncio.create_task(_flush_group(group_id))


async def _flush_group(group_id: str) -> None:
    try:
        await asyncio.sleep(GROUP_DELAY)
        messages = _group_buffers.pop(group_id, [])
        _group_tasks.pop(group_id, None)
        if messages:
            await process_media_group(messages)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("album_flush_failed", error=str(exc))


async def _on_message(message: Any) -> None:
    if _is_command(message):
        await _handle_command(message)
        return
    group_id = getattr(message, "media_group_id", None)
    if group_id is not None:
        _buffer_group(str(group_id), message)
        return
    await _process_with_retry(process_message, message)


async def _on_edited(message: Any) -> None:
    await _process_with_retry(process_edit, message)


async def start() -> None:
    """启动长轮询，直到被取消。"""
    bot = await get_bot()
    if bot is None:
        log.warning("bot_token_missing_skip_bot_ingest")
        return

    from aiogram import Dispatcher

    dp = Dispatcher()
    dp.message.register(_on_message)
    dp.edited_message.register(_on_edited)
    dp.channel_post.register(_on_message)
    dp.edited_channel_post.register(_on_edited)
    dp.callback_query.register(_on_callback)
    from vaultpup.ingest.inline import handle_inline_query

    dp.inline_query.register(handle_inline_query)
    await sync_commands(bot)
    from vaultpup.settings.botapi_manager import get_manager

    manager = get_manager()
    log.info("bot_polling_started", api_base=manager.active_api_base(), mode=manager.mode())
    await dp.start_polling(bot, handle_signals=False)


async def ensure_running() -> bool:
    """在已引导、Local Bot API 运行或官方回退可用且有 token 时确保轮询任务存在。"""
    global _task
    from vaultpup.settings.botapi_manager import get_manager
    from vaultpup.settings.service import get_settings_service

    if _task is not None and not _task.done():
        return True
    if not get_settings_service().is_onboarded():
        return False
    manager = get_manager()
    if not manager.is_running() and not manager.is_official_fallback():
        log.info("bot_ingest_skip_botapi_not_running", mode=manager.mode())
        return False
    if await get_bot() is None:
        return False
    _task = asyncio.create_task(_poll_forever())
    return True


async def on_botapi_mode_changed() -> None:
    """Local 与官方回退切换后重建 Bot 会话并重启轮询。"""
    global _task
    task = _task
    _task = None
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    await close_bot()
    await ensure_running()


async def _poll_forever() -> None:
    while True:
        try:
            await start()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("bot_polling_stopped", error=str(exc))
        await asyncio.sleep(30)


async def stop() -> None:
    global _task
    task = _task
    _task = None
    for group_task in list(_group_tasks.values()):
        if not group_task.done():
            group_task.cancel()
    _group_tasks.clear()
    _group_buffers.clear()
    _rate_limiter.clear()
    _notified_message_ids.clear()
    _rate_limit_audit_at.clear()
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    await close_bot()
