"""会话列表偏好：置顶、手动排序与统一排序规则。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select

from vaultpup.db.models import ConversationPref, LocalThread, Message, utcnow
from vaultpup.db.session import session_scope

KINDS = {"local", "source"}


def _normalize_ref(kind: str, ref_id: Any) -> tuple[str, int]:
    if kind not in KINDS:
        raise ValueError("kind 仅支持 local/source")
    if isinstance(ref_id, bool):
        raise ValueError("ref_id 必须是整数")
    try:
        value = int(str(ref_id).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("ref_id 必须是整数") from exc
    if kind == "local" and value <= 0:
        raise ValueError("本地会话 ID 必须是正整数")
    if kind == "source" and value == 0:
        raise ValueError("来源会话 ID 不能为 0")
    return str(value), value


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _pref_fields(row: ConversationPref | None) -> dict[str, Any]:
    return {
        "pinned": bool(row and row.pinned_at is not None),
        "pinned_at": _iso(row.pinned_at) if row else None,
        "sort_order": float(row.sort_order) if row and row.sort_order is not None else None,
    }


def _pref_dict(row: ConversationPref) -> dict[str, Any]:
    return {"kind": row.kind, "ref_id": row.ref_id, **_pref_fields(row)}


def get_pref(db, kind: str, ref_id: Any) -> dict[str, Any] | None:
    ref, _ = _normalize_ref(kind, ref_id)
    row = db.get(ConversationPref, (kind, ref))
    return _pref_fields(row) if row is not None else None


def pref_map(kind: str) -> dict[str, dict[str, Any]]:
    with session_scope() as db:
        rows = db.scalars(select(ConversationPref).where(ConversationPref.kind == kind)).all()
        return {row.ref_id: _pref_fields(row) for row in rows}


def _require_target(db, kind: str, value: int) -> None:
    if kind == "local":
        target = db.get(LocalThread, value)
    else:
        target = db.scalar(
            select(Message.id)
            .where(Message.tg_chat_id == value, Message.is_deleted.is_(False))
            .limit(1)
        )
    if target is None:
        raise LookupError("会话不存在")


def set_pinned(kind: str, ref_id: Any, pinned: bool) -> dict[str, Any]:
    ref, value = _normalize_ref(kind, ref_id)
    with session_scope() as db:
        _require_target(db, kind, value)
        row = db.get(ConversationPref, (kind, ref))
        if pinned:
            if row is None:
                row = ConversationPref(kind=kind, ref_id=ref, pinned_at=utcnow())
                db.add(row)
            elif row.pinned_at is None:
                row.pinned_at = utcnow()
                row.sort_order = None
            db.flush()
            return _pref_dict(row)
        if row is None:
            return {"kind": kind, "ref_id": ref, **_pref_fields(None)}
        db.delete(row)
        db.flush()
        return {"kind": kind, "ref_id": ref, **_pref_fields(None)}


def set_order(kind: str, ids: Iterable[Any], pinned: bool) -> list[dict[str, Any]]:
    parsed: list[tuple[str, int]] = []
    seen: set[str] = set()
    for raw in ids:
        ref, value = _normalize_ref(kind, raw)
        if ref in seen:
            continue
        seen.add(ref)
        parsed.append((ref, value))
    if not parsed:
        raise ValueError("ids 必须是非空整数数组")
    with session_scope() as db:
        out: list[dict[str, Any]] = []
        for index, (ref, value) in enumerate(parsed):
            _require_target(db, kind, value)
            row = db.get(ConversationPref, (kind, ref))
            if pinned:
                if row is None or row.pinned_at is None:
                    raise ValueError("置顶排序只能包含已置顶会话")
            else:
                if row is not None and row.pinned_at is not None:
                    raise ValueError("普通排序不能包含已置顶会话")
                if row is None:
                    row = ConversationPref(kind=kind, ref_id=ref)
                    db.add(row)
            row.sort_order = float(index)
            db.flush()
            out.append(_pref_dict(row))
        existing = db.scalars(
            select(ConversationPref).where(ConversationPref.kind == kind)
        ).all()
        for row in existing:
            if row.ref_id in seen:
                continue
            in_pinned = row.pinned_at is not None
            if in_pinned == pinned:
                row.sort_order = None
        db.flush()
        return out

def reset_order(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError("kind 仅支持 local/source")
    with session_scope() as db:
        rows = db.scalars(select(ConversationPref).where(ConversationPref.kind == kind)).all()
        for row in rows:
            if row.pinned_at is None:
                db.delete(row)
            else:
                row.sort_order = None
        db.flush()


def _timestamp(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def sort_conversations(
    items: list[dict[str, Any]],
    prefs: dict[str, dict[str, Any]],
    *,
    kind: str,
    activity_field: str,
) -> list[dict[str, Any]]:
    ref_field = "id" if kind == "local" else "tg_chat_id"

    def key(item: dict[str, Any]) -> tuple[Any, ...]:
        ref = str(item.get(ref_field))
        pref = prefs.get(ref)
        activity = _timestamp(item.get(activity_field))
        if pref and pref.get("pinned_at"):
            if pref.get("sort_order") is None:
                return (0, 0, -_timestamp(pref["pinned_at"]), -activity, ref)
            return (0, 1, float(pref["sort_order"]), -activity, ref)
        if pref and pref.get("sort_order") is not None:
            return (1, 1, float(pref["sort_order"]), -activity, ref)
        return (1, 0, -activity, 0.0, ref)

    return sorted(items, key=key)


def remove_pref(kind: str, ref_id: Any) -> None:
    ref, _ = _normalize_ref(kind, ref_id)
    with session_scope() as db:
        row = db.get(ConversationPref, (kind, ref))
        if row is not None:
            db.delete(row)
            db.flush()
