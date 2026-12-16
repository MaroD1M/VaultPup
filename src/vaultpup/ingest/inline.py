from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from vaultpup.logging import get_logger

log = get_logger(__name__)

INLINE_LIMIT = 10
TITLE_LIMIT = 80
DESCRIPTION_LIMIT = 120
SUMMARY_LIMIT = 200
SOURCE_LIMIT = 60
TEXT_LIMIT = 3500


def _t(lang: str, zh: str, en: str) -> str:
    return zh if lang == "zh" else en


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[: max(0, limit - 1)] + "…"
    return text


def _clip(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)] + "…"


def _source(message: Any, lang: str) -> str:
    source = (
        getattr(message, "forward_name", None)
        or getattr(message, "sender_name", None)
        or getattr(message, "chat_title", None)
    )
    return _clean(source, SOURCE_LIMIT) or _t(lang, "未知来源", "Unknown source")


def _summary(message: Any, lang: str) -> str:
    body = getattr(message, "text", None) or getattr(message, "caption", None)
    if body:
        return _clean(body, SUMMARY_LIMIT)
    content_type = getattr(message, "content_type", None) or "message"
    return f"[{content_type}]"


def _media_count(message: Any) -> int:
    return len(getattr(message, "media", None) or [])


def _date(value: Any) -> str:
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    try:
        from vaultpup.settings.service import get_settings_service

        tz: Any = ZoneInfo(get_settings_service().get_timezone())
    except Exception:
        tz = timezone.utc
    return value.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def _deep_link(message: Any, svc: Any) -> str | None:
    if not svc.get_public_base_url():
        return None
    return svc.get_message_deep_link(getattr(message, "id", None), absolute=True)


def _title(message: Any, lang: str) -> str:
    source = _source(message, lang)
    summary = _summary(message, lang)
    return _clean(f"{source} — {summary}", TITLE_LIMIT) if summary else _clean(source, TITLE_LIMIT)


def _description(message: Any, lang: str) -> str:
    date = _date(getattr(message, "date", None)) or _t(lang, "未知日期", "Unknown date")
    content_type = getattr(message, "content_type", None) or "message"
    media = _media_count(message)
    return _clean(
        f"{date} · {content_type} · {_t(lang, '媒体', 'Media')} {media}",
        DESCRIPTION_LIMIT,
    )


def _escape_text(value: str, limit: int) -> str:
    escaped = html.escape(_clip(value, limit), quote=False)
    if len(escaped) <= limit:
        return escaped
    segment = escaped[: limit - 1]
    amp = segment.rfind("&")
    if amp != -1 and ";" not in segment[amp:]:
        segment = segment[:amp]
    return segment + "…"


def _input_text(message: Any, lang: str, link: str | None) -> str:
    summary = _summary(message, lang)
    lines = [
        f"#{getattr(message, 'id', '?')} · {_date(getattr(message, 'date', None))}",
        f"{_t(lang, '来源', 'Source')}: {_source(message, lang)}",
    ]
    if summary:
        lines.append(f"{_t(lang, '摘要', 'Summary')}: {summary}")
    lines.append(
        f"{_t(lang, '类型', 'Type')}: {getattr(message, 'content_type', None) or 'message'}"
        f" · {_t(lang, '媒体', 'Media')}: {_media_count(message)}"
    )
    if link:
        lines.append(f"{_t(lang, '链接', 'Link')}: {link}")
    return _escape_text("\n".join(lines), TEXT_LIMIT)


def _article(message: Any, lang: str, svc: Any) -> Any:
    from aiogram.types import InlineQueryResultArticle, InputTextMessageContent

    link = _deep_link(message, svc)
    return InlineQueryResultArticle(
        id=f"m{int(getattr(message, 'id'))}",
        title=_title(message, lang),
        description=_description(message, lang),
        input_message_content=InputTextMessageContent(
            message_text=_input_text(message, lang, link),
            parse_mode="HTML",
        ),
    )


def results_for(query: str, *, lang: str = "zh") -> list[Any]:
    q = (query or "").strip()
    if not q:
        return []

    from vaultpup.db import repository, search
    from vaultpup.settings.service import get_settings_service

    svc = get_settings_service()
    try:
        ids = search.search_messages(q, limit=INLINE_LIMIT)
    except Exception as exc:
        log.warning("inline_search_failed", error=str(exc))
        return []

    results: list[Any] = []
    for message_id in ids[:INLINE_LIMIT]:
        try:
            message = repository.get_message(message_id)
        except Exception as exc:
            log.warning("inline_load_failed", message_id=message_id, error=str(exc))
            continue
        if message is None or getattr(message, "is_deleted", False):
            continue
        try:
            results.append(_article(message, lang, svc))
        except Exception as exc:
            log.warning("inline_build_failed", message_id=message_id, error=str(exc))
    return results


async def handle_inline_query(inline_query: Any) -> None:
    try:
        from vaultpup.settings.service import get_settings_service

        svc = get_settings_service()
        user_id = getattr(getattr(inline_query, "from_user", None), "id", None)
        if user_id not in svc.get_admin_tg_ids():
            await inline_query.answer([], cache_time=0, is_personal=True)
            return
        lang = svc.get_language()
        query = getattr(inline_query, "query", "") or ""
        await inline_query.answer(results_for(query, lang=lang), cache_time=0, is_personal=True)
    except Exception as exc:
        log.warning("inline_query_failed", error=str(exc))
        try:
            await inline_query.answer([], cache_time=0, is_personal=True)
        except Exception:
            pass
