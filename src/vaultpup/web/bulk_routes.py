"""批量消息操作：收藏、加标签、加入文件夹、删除、导出。"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from vaultpup.access import pending as pending_mod
from vaultpup.db import org_repo, repository
from vaultpup.export.exporter import export_html_text, export_json_text, export_package
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/messages/bulk", dependencies=[Depends(require_user)])
MAX_IDS = 200


def _ids(value: Any) -> list[int]:
    if not isinstance(value, list) or not value:
        raise HTTPException(status_code=400, detail="ids 必须是非空整数数组")
    out: list[int] = []
    seen: set[int] = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            raise HTTPException(status_code=400, detail="ids 必须是非空整数数组")
        if item not in seen:
            seen.add(item)
            out.append(item)
    if len(out) > MAX_IDS:
        raise HTTPException(status_code=400, detail=f"一次最多操作 {MAX_IDS} 条")
    return out


@router.post("/favorite")
def bulk_favorite(body: dict, user: str = Depends(require_user)) -> dict:
    ids = _ids(body.get("ids"))
    favorite = bool(body.get("favorite", True))
    changed = org_repo.set_messages_favorite(ids, favorite)
    pending_mod.audit(
        "message.bulk.favorite", actor=user, target=f"{len(ids)} messages",
        detail=f"favorite={favorite} changed={changed}",
    )
    return {"ok": True, "changed": changed}


@router.post("/tags")
def bulk_tags(body: dict, user: str = Depends(require_user)) -> dict:
    ids = _ids(body.get("ids"))
    try:
        added = org_repo.add_tag_to_messages(ids, body.get("tag"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    pending_mod.audit(
        "message.bulk.tag", actor=user, target=f"{len(ids)} messages",
        detail=f"tag={body.get('tag')} added={added}",
    )
    return {"ok": True, "added": added}


@router.post("/folders")
def bulk_folder(body: dict, user: str = Depends(require_user)) -> dict:
    ids = _ids(body.get("ids"))
    folder_id = body.get("folder_id")
    if isinstance(folder_id, bool) or not isinstance(folder_id, int):
        raise HTTPException(status_code=400, detail="folder_id 必须是整数")
    try:
        added = org_repo.add_messages_to_folder(folder_id, ids)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    pending_mod.audit(
        "message.bulk.folder", actor=user, target=f"{len(ids)} messages",
        detail=f"folder={folder_id} added={added}",
    )
    return {"ok": True, "added": added}


@router.post("/delete")
def bulk_delete(body: dict, user: str = Depends(require_user)) -> dict:
    ids = _ids(body.get("ids"))
    deleted = 0
    for message_id in ids:
        result = repository.soft_delete_message(message_id)
        if result is None:
            continue
        deleted += 1
    pending_mod.audit(
        "message.bulk.delete", actor=user, target=f"{len(ids)} messages",
        detail=f"soft_deleted={deleted}",
    )
    from vaultpup.web.ws import notify_all

    notify_all({"type": "chats-changed"})
    return {"ok": True, "deleted": deleted, "deleted_files": 0}


@router.post("/export")
def bulk_export(body: dict, user: str = Depends(require_user)) -> Response:
    ids = _ids(body.get("ids"))
    fmt = str(body.get("format") or "json").lower()
    if fmt not in ("json", "html", "package"):
        raise HTTPException(status_code=400, detail="format 仅支持 json/html/package")
    pending_mod.audit(
        "message.bulk.export", actor=user, target=f"{len(ids)} messages", detail=fmt,
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if fmt == "package":
        tmp = tempfile.NamedTemporaryFile(prefix="vaultpup-selected-", suffix=".zip", delete=False)
        tmp.close()
        dest = Path(tmp.name)
        try:
            export_package(dest, "all", ids)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return FileResponse(
            dest,
            media_type="application/zip",
            filename=f"vaultpup-selected-{stamp}.zip",
            background=BackgroundTask(dest.unlink, missing_ok=True),
        )
    if fmt == "html":
        text = export_html_text("all", ids)
        media_type = "text/html; charset=utf-8"
        ext = "html"
    else:
        text = export_json_text("all", ids)
        media_type = "application/json; charset=utf-8"
        ext = "json"
    return Response(
        content=text,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="vaultpup-selected-{stamp}.{ext}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
