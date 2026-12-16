"""安全观察 API：最小元数据列表、汇总、导出与处置。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from vaultpup.access import pending as pending_mod
from vaultpup.access import security
from vaultpup.web.auth import require_user

router = APIRouter(
    prefix="/api/security", dependencies=[Depends(require_user)]
)


def _target_id(row) -> int | None:
    if row.kind == "user":
        return row.tg_user_id if row.tg_user_id is not None else row.tg_chat_id
    return row.tg_chat_id if row.tg_chat_id is not None else row.tg_user_id


def _item(row) -> dict:
    item = security.event_dict(row)
    target = _target_id(row)
    item.update(
        {
            "avatar_kind": "user" if row.kind == "user" else "chat",
            "avatar_id": target,
            "target_id": target,
        }
    )
    return item


@router.get("/events")
def list_events(
    status: str | None = None,
    event_type: str | None = None,
    q: str | None = None,
    days: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    if status is not None and status not in security.EVENT_STATUSES:
        raise HTTPException(status_code=400, detail="非法安全事件状态")
    if event_type is not None and event_type not in security.EVENT_TYPES:
        raise HTTPException(status_code=400, detail="非法安全事件类型")
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    rows, total = security.list_events_page(
        limit,
        offset=offset,
        status=status,
        event_type=event_type,
        q=q,
        days=days,
    )
    next_offset = offset + len(rows)
    return {
        "items": [_item(row) for row in rows],
        "total": total,
        "next_offset": next_offset if next_offset < total else None,
        "summary": security.summary(),
    }


@router.get("/summary")
def get_summary() -> dict:
    return security.summary()


def _csv_safe(value: object) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{text}"
    return text


@router.get("/events/export")
def export_events(
    status: str | None = None,
    event_type: str | None = None,
    q: str | None = None,
    days: int | None = None,
    limit: int = 5000,
) -> Response:
    rows, _total = security.list_events_page(
        min(max(1, limit), 5000),
        offset=0,
        status=status,
        event_type=event_type,
        q=q,
        days=days,
    )
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "first_seen",
            "last_seen",
            "kind",
            "tg_user_id",
            "tg_chat_id",
            "username",
            "display_name",
            "event_types",
            "command_name",
            "content_type",
            "media_count",
            "size_bytes",
            "text_length",
            "risk_flags",
            "status",
            "count",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                _csv_safe(row.first_seen.isoformat() if row.first_seen else ""),
                _csv_safe(row.last_seen.isoformat() if row.last_seen else ""),
                _csv_safe(row.kind),
                _csv_safe(row.tg_user_id),
                _csv_safe(row.tg_chat_id),
                _csv_safe(row.username),
                _csv_safe(row.display_name),
                _csv_safe(row.event_types),
                _csv_safe(row.command_name),
                _csv_safe(row.content_type),
                _csv_safe(row.media_count),
                _csv_safe(row.size_bytes),
                _csv_safe(row.text_length),
                _csv_safe(row.risk_flags),
                _csv_safe(row.status),
                _csv_safe(row.count),
            ]
        )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="vaultpup-security-{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/events/{event_id}/ignore")
def ignore_event(event_id: int, user: str = Depends(require_user)) -> dict:
    if not security.set_status(event_id, "ignored"):
        raise HTTPException(status_code=404, detail="安全事件不存在")
    pending_mod.audit("security.ignore", actor=user, target=f"security:{event_id}")
    return {"ok": True}


@router.post("/events/{event_id}/allow")
def allow_event(event_id: int, user: str = Depends(require_user)) -> dict:
    row = security.get_event(event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="安全事件不存在")
    pending_mod.add_rule(
        row.kind,
        _target_id(row),
        "allow",
        username=row.username,
        title=row.display_name,
        actor=user,
    )
    security.set_status(event_id, "allowlisted")
    pending_mod.audit("security.allow", actor=user, target=f"security:{event_id}")
    return {"ok": True}


@router.post("/events/{event_id}/deny")
def deny_event(event_id: int, user: str = Depends(require_user)) -> dict:
    row = security.get_event(event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="安全事件不存在")
    pending_mod.add_rule(
        row.kind,
        _target_id(row),
        "deny",
        username=row.username,
        title=row.display_name,
        actor=user,
    )
    security.set_status(event_id, "denied")
    pending_mod.audit("security.deny", actor=user, target=f"security:{event_id}")
    return {"ok": True}


@router.delete("/events/{event_id}")
def delete_event(event_id: int, user: str = Depends(require_user)) -> dict:
    if not security.delete_event(event_id):
        raise HTTPException(status_code=404, detail="安全事件不存在")
    pending_mod.audit("security.delete", actor=user, target=f"security:{event_id}")
    return {"ok": True}


@router.post("/events/clear")
def clear_events(
    status: str | None = None, user: str = Depends(require_user)
) -> dict:
    removed = security.clear_events(status=status)
    pending_mod.audit(
        "security.clear", actor=user, detail=f"status={status or 'all'} removed={removed}"
    )
    return {"removed": removed}
