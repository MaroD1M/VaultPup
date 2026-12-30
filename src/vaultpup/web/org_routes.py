"""整理功能 API：标签、文件夹、收藏、备注与消息详情。

主代理只需 ``from vaultpup.web.org_routes import router as org_router`` 并在
SPA 兜底路由之前 ``router.include_router(org_router)``。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.access import pending as pending_mod
from vaultpup.db import org_repo
from vaultpup.web.auth import require_user
from vaultpup.web.serialize import message_dict

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


def _bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _not_found(exc: LookupError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _clamp_limit(limit: int) -> int:
    return max(1, min(limit, 200))


@router.get("/tags")
def list_tags() -> dict:
    return {"items": org_repo.list_tags()}


@router.post("/tags")
def create_tag(body: dict) -> dict:
    try:
        return org_repo.create_tag(body.get("name"), body.get("color"))
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.post("/messages/{message_id}/tags")
def set_message_tags(message_id: int, body: dict) -> dict:
    try:
        tags = org_repo.set_message_tags(message_id, body.get("tags"))
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc
    return {"message_id": message_id, "tags": tags}


@router.post("/messages/{message_id}/favorite")
def toggle_favorite(message_id: int) -> dict:
    try:
        is_favorite = org_repo.toggle_favorite(message_id)
    except LookupError as exc:
        raise _not_found(exc) from exc
    return {"message_id": message_id, "is_favorite": is_favorite}


@router.get("/tags/{tag_id}/messages")
def list_messages_by_tag(tag_id: int, limit: int = 50) -> dict:
    if org_repo.get_tag(tag_id) is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    items = org_repo.list_messages_by_tag(tag_id, _clamp_limit(limit))
    return {"items": [message_dict(m) for m in items]}


@router.get("/favorites")
def list_favorites(limit: int = 200, offset: int = 0) -> dict:
    safe_limit = max(1, min(int(limit), 200))
    safe_offset = max(0, int(offset))
    rows = org_repo.list_favorites(safe_limit + 1, safe_offset)
    has_more = len(rows) > safe_limit
    rows = rows[:safe_limit]
    return {
        "items": [message_dict(m) for m in rows],
        "has_more": has_more,
        "next_offset": safe_offset + len(rows) if has_more else None,
    }


@router.put("/messages/{message_id}/note")
def upsert_note(message_id: int, body: dict) -> dict:
    if "body" not in body:
        raise HTTPException(status_code=400, detail="缺少 body 字段")
    try:
        note = org_repo.upsert_note(message_id, body.get("body"))
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc
    return {"message_id": message_id, "note": note}


@router.get("/folders")
def list_folders() -> dict:
    return {"items": org_repo.list_folders()}


@router.get("/folders/{folder_id}/messages")
def list_messages_by_folder(folder_id: int, limit: int = 50) -> dict:
    if org_repo.get_folder(folder_id) is None:
        raise HTTPException(status_code=404, detail="文件夹不存在")
    items = org_repo.list_messages_by_folder(folder_id, _clamp_limit(limit))
    return {"items": [message_dict(m) for m in items]}


@router.post("/folders")
def create_folder(body: dict) -> dict:
    try:
        return org_repo.create_folder(body.get("name"), body.get("parent_id"))
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc


@router.post("/folders/{folder_id}/messages")
def add_messages_to_folder(folder_id: int, body: dict) -> dict:
    try:
        added = org_repo.add_messages_to_folder(folder_id, body.get("message_ids"))
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc
    return {"folder_id": folder_id, "added": added}


@router.patch("/folders/{folder_id}")
def update_folder(folder_id: int, body: dict) -> dict:
    kwargs: dict = {}
    if "name" in body:
        kwargs["name"] = body.get("name")
    if "parent_id" in body:
        kwargs["parent_id"] = body.get("parent_id")
    try:
        return org_repo.update_folder(folder_id, **kwargs)
    except ValueError as exc:
        raise _bad_request(exc) from exc
    except LookupError as exc:
        raise _not_found(exc) from exc


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: int) -> dict:
    try:
        org_repo.delete_folder(folder_id)
    except LookupError as exc:
        raise _not_found(exc) from exc
    return {"ok": True}


@router.get("/messages/lookup")
def lookup_message(chat_id: int, tg_id: int) -> dict:
    from vaultpup.db.repository import lookup_message_id

    local_id = lookup_message_id(chat_id, tg_id)
    if local_id is None:
        raise HTTPException(status_code=404, detail="关联消息未归档")
    return {"id": local_id}


@router.delete("/messages/{message_id}")
def delete_message(message_id: int, user: str = Depends(require_user)) -> dict:
    from vaultpup.db.repository import soft_delete_message

    result = soft_delete_message(message_id)
    if result is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    pending_mod.audit(
        "message.trash", actor=user, target=f"message:{message_id}", detail="soft_delete"
    )
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True, "soft_deleted": True}


@router.post("/messages/{message_id}/restore")
def restore_message(message_id: int, user: str = Depends(require_user)) -> dict:
    from vaultpup.db.repository import restore_message as _restore

    if not _restore(message_id):
        raise HTTPException(status_code=404, detail="回收站消息不存在")
    pending_mod.audit("message.restore", actor=user, target=f"message:{message_id}")
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True}


@router.delete("/messages/{message_id}/purge")
def purge_message(message_id: int, user: str = Depends(require_user)) -> dict:
    from vaultpup.db.repository import purge_message as _purge

    result = _purge(message_id)
    if result is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    removed = 0
    for raw in result["blob_paths"] + result["thumb_paths"] + result.get("local_paths", []):
        target = Path(raw)
        if not target.exists():
            continue
        try:
            target.unlink()
            removed += 1
        except OSError:
            continue
    pending_mod.audit(
        "message.purge",
        actor=user,
        target=f"message:{message_id}",
        detail=f"files={removed} shares={result['share_links']}",
    )
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True, "deleted_files": removed, "share_links": result["share_links"]}


@router.get("/trash")
def list_trash(limit: int = 100, offset: int = 0, q: str | None = None) -> dict:
    from vaultpup.db.repository import list_trash as _list_trash

    safe_limit = max(1, min(int(limit), 1000))
    safe_offset = max(0, int(offset))
    rows = _list_trash(safe_limit + 1, safe_offset, q)
    has_more = len(rows) > safe_limit
    rows = rows[:safe_limit]
    return {
        "items": [
            {
                **message_dict(row),
                "kind": "message",
                "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            }
            for row in rows
        ],
        "next_offset": safe_offset + len(rows) if has_more else None,
    }


@router.get("/messages/{message_id}/revisions")
def list_revisions(message_id: int, limit: int = 100) -> dict:
    from vaultpup.db import repository

    if repository.get_message(message_id) is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    rows = repository.list_message_revisions(message_id, limit=max(1, min(limit, 200)))
    return {
        "items": [
            {
                "id": row.id,
                "text": row.text,
                "caption": row.caption,
                "entities": row.entities_json or [],
                "caption_entities": row.caption_entities_json or [],
                "quote_text": row.quote_text,
                "edit_date": row.edit_date.isoformat() if row.edit_date else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }


@router.patch("/messages/{message_id}/content")
def edit_message_content(message_id: int, body: dict, user: str = Depends(require_user)) -> dict:
    from vaultpup.db import repository

    if "text" not in body and "caption" not in body:
        raise HTTPException(status_code=400, detail="需要提供 text 或 caption")
    text = body.get("text")
    caption = body.get("caption")
    if text is not None and not isinstance(text, str):
        raise HTTPException(status_code=400, detail="text 必须是字符串或 null")
    if caption is not None and not isinstance(caption, str):
        raise HTTPException(status_code=400, detail="caption 必须是字符串或 null")
    if (text and len(text) > 100_000) or (caption and len(caption) > 100_000):
        raise HTTPException(status_code=400, detail="内容过长")
    updated_id = repository.edit_message_local(
        message_id,
        text=text,
        caption=caption,
        update_text="text" in body,
        update_caption="caption" in body,
        actor=user,
    )
    if updated_id is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    pending_mod.audit("message.local_edit", actor=user, target=f"message:{updated_id}")
    return {"ok": True}


@router.post("/messages/{message_id}/revert")
def revert_message_content(message_id: int, user: str = Depends(require_user)) -> dict:
    from vaultpup.db import repository

    if repository.revert_message_local(message_id, actor=user) is None:
        raise HTTPException(status_code=404, detail="消息不存在或没有本地编辑")
    pending_mod.audit("message.local_revert", actor=user, target=f"message:{message_id}")
    return {"ok": True}


@router.get("/messages/{message_id}")
def get_message_detail(message_id: int) -> dict:
    detail = org_repo.get_message_detail(message_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="消息不存在")
    return {
        **message_dict(detail["message"]),
        "tags": detail["tags"],
        "is_favorite": detail["is_favorite"],
        "note": detail["note"],
    }
