"""保存搜索：查询词 + 类型/聊天过滤条件。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from vaultpup.db.models import SavedSearch, utcnow
from vaultpup.db.session import session_scope

CONTENT_TYPES = {
    "text", "photo", "video", "animation", "document",
    "audio", "voice", "sticker", "video_note",
}


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("名称不能为空")
    name = value.strip()
    if len(name) > 128:
        raise ValueError("名称不能超过 128 个字符")
    return name


def _query(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("搜索词不能为空")
    query = value.strip()
    if len(query) > 500:
        raise ValueError("搜索词不能超过 500 个字符")
    return query


def _filters(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("filters 必须是对象")
    out: dict[str, Any] = {}
    content_type = value.get("type")
    if content_type not in (None, "", "all"):
        if content_type not in CONTENT_TYPES:
            raise ValueError("filters.type 非法")
        out["type"] = content_type
    chat_id = value.get("chat_id")
    if chat_id not in (None, ""):
        if isinstance(chat_id, bool):
            raise ValueError("filters.chat_id 必须是整数")
        try:
            out["chat_id"] = int(chat_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("filters.chat_id 必须是整数") from exc
    for key in ("date_from", "date_to", "sender"):
        raw = value.get(key)
        if raw not in (None, ""):
            if not isinstance(raw, str):
                raise ValueError(f"filters.{key} 必须是字符串")
            out[key] = raw.strip()
    for key in ("tag_id", "folder_id"):
        raw = value.get(key)
        if raw not in (None, ""):
            if isinstance(raw, bool):
                raise ValueError(f"filters.{key} 必须是整数")
            try:
                out[key] = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"filters.{key} 必须是整数") from exc
    has_media = value.get("has_media")
    if isinstance(has_media, bool):
        out["has_media"] = has_media
    scope = value.get("scope")
    if scope not in (None, ""):
        if scope not in ("all", "source", "local"):
            raise ValueError("filters.scope 非法")
        out["scope"] = scope
    return out


def _dict(row: SavedSearch) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "query": row.query,
        "filters": row.filters_json or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_saved_searches() -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.scalars(select(SavedSearch).order_by(SavedSearch.updated_at.desc(), SavedSearch.id.desc()))
        return [_dict(row) for row in rows]


def create_saved_search(name: Any, query: Any, filters: Any = None) -> dict[str, Any]:
    clean_name = _name(name)
    clean_query = _query(query)
    clean_filters = _filters(filters)
    with session_scope() as db:
        if db.scalar(select(SavedSearch.id).where(SavedSearch.name == clean_name)):
            raise ValueError("已存在同名保存搜索")
        row = SavedSearch(name=clean_name, query=clean_query, filters_json=clean_filters or None)
        db.add(row)
        db.flush()
        return _dict(row)


def update_saved_search(
    search_id: int,
    *,
    name: Any = None,
    query: Any = None,
    filters: Any = None,
) -> dict[str, Any]:
    with session_scope() as db:
        row = db.get(SavedSearch, search_id)
        if row is None:
            raise LookupError("保存搜索不存在")
        if name is not None:
            clean_name = _name(name)
            conflict = db.scalar(
                select(SavedSearch.id).where(
                    SavedSearch.name == clean_name, SavedSearch.id != search_id
                )
            )
            if conflict:
                raise ValueError("已存在同名保存搜索")
            row.name = clean_name
        if query is not None:
            row.query = _query(query)
        if filters is not None:
            row.filters_json = _filters(filters) or None
        row.updated_at = utcnow()
        db.flush()
        return _dict(row)


def delete_saved_search(search_id: int) -> bool:
    with session_scope() as db:
        row = db.get(SavedSearch, search_id)
        if row is None:
            return False
        db.delete(row)
        return True
