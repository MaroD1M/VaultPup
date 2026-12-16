"""保存搜索 API。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.db import saved_searches as repo
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/saved-searches", dependencies=[Depends(require_user)])


@router.get("")
def list_saved() -> dict:
    return {"items": repo.list_saved_searches()}


@router.post("")
def create_saved(body: dict) -> dict:
    try:
        return repo.create_saved_search(body.get("name"), body.get("query"), body.get("filters"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{search_id}")
def update_saved(search_id: int, body: dict) -> dict:
    kwargs = {}
    for key in ("name", "query", "filters"):
        if key in body:
            kwargs[key] = body.get(key)
    try:
        return repo.update_saved_search(search_id, **kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{search_id}")
def delete_saved(search_id: int) -> dict:
    if not repo.delete_saved_search(search_id):
        raise HTTPException(status_code=404, detail="保存搜索不存在")
    return {"ok": True}
