"""会话列表偏好 API：置顶、手动排序与恢复默认排序。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.access import pending as pending_mod
from vaultpup.db import conversation_repo
from vaultpup.web.auth import require_user
from vaultpup.web.ws import notify_all

router = APIRouter(prefix="/api/conversation-prefs", dependencies=[Depends(require_user)])


def _bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _not_found(exc: LookupError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _notify(kind: str) -> None:
    notify_all({"type": "conversation-prefs", "kind": kind})


@router.patch("/{kind}/{ref_id}")
def patch_pinned(kind: str, ref_id: str, body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    pinned = body.get("pinned")
    if not isinstance(pinned, bool):
        raise HTTPException(status_code=400, detail="pinned 必须是布尔值")
    try:
        pref = conversation_repo.set_pinned(kind, ref_id, pinned)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc
    pending_mod.audit(
        "conversation.pin",
        actor=user,
        target=f"{kind}:{ref_id}",
        detail=f"pinned={pinned}",
    )
    _notify(kind)
    return {"ok": True, "pref": pref}


@router.put("/{kind}/order")
def put_order(kind: str, body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    ids = body.get("ids")
    pinned = body.get("pinned", False)
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="ids 必须是非空整数数组")
    if not isinstance(pinned, bool):
        raise HTTPException(status_code=400, detail="pinned 必须是布尔值")
    try:
        prefs = conversation_repo.set_order(kind, ids, pinned)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc
    pending_mod.audit(
        "conversation.order",
        actor=user,
        target=kind,
        detail=f"pinned={pinned} count={len(prefs)}",
    )
    _notify(kind)
    return {"ok": True, "items": prefs}


@router.delete("/{kind}/order")
def delete_order(kind: str, user: str = Depends(require_user)) -> dict:
    try:
        conversation_repo.reset_order(kind)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    pending_mod.audit("conversation.order.reset", actor=user, target=kind)
    _notify(kind)
    return {"ok": True}
