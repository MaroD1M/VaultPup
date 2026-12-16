"""提醒 API。

主代理只需 ``from vaultpup.web.reminder_routes import router as reminder_router``
并在 SPA 兜底路由之前 ``router.include_router(reminder_router)``。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.access import pending as pending_mod
from vaultpup.db import reminders
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


@router.post("/messages/{message_id}/reminder")
def create_reminder(message_id: int, body: dict) -> dict:
    if "remind_at" not in body:
        raise HTTPException(status_code=400, detail="缺少 remind_at 字段")
    try:
        return reminders.create_reminder(message_id, body.get("remind_at"))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reminders")
def list_reminders(status: str = "pending", limit: int = 100) -> dict:
    try:
        items = reminders.list_reminders(status=status, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"items": items}


@router.delete("/reminders/{reminder_id}")
def delete_reminder(reminder_id: int) -> dict:
    try:
        reminders.delete_reminder(reminder_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/reminders/bulk-delete")
def bulk_delete_reminders(body: dict, user: str = Depends(require_user)) -> dict:
    raw = body.get("ids")
    if not isinstance(raw, list) or not raw:
        raise HTTPException(status_code=400, detail="ids 必须是非空整数数组")
    ids: list[int] = []
    seen: set[int] = set()
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            raise HTTPException(status_code=400, detail="ids 必须是非空整数数组")
        if item not in seen:
            seen.add(item)
            ids.append(item)
    if len(ids) > 200:
        raise HTTPException(status_code=400, detail="一次最多操作 200 个提醒")
    deleted = reminders.delete_reminders(ids)
    pending_mod.audit(
        "reminder.bulk.delete", actor=user, target=f"{len(ids)} reminders",
        detail=f"deleted={deleted}",
    )
    return {"ok": True, "deleted": deleted}
