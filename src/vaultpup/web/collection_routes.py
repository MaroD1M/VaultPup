"""本地会话收集链接：管理接口与公开匿名提交（只写不读）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile

from vaultpup.access import pending as pending_mod
from vaultpup.access.rate_limit import RateLimiter
from vaultpup.db import collection_repo
from vaultpup.logging import get_logger
from vaultpup.web.auth import require_user
from vaultpup.web.local_storage import (
    MAX_TEXT,
    cleanup_paths,
    limits,
    save_thread_uploads,
)

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])
public_router = APIRouter(prefix="/api/public", tags=["public"])
log = get_logger(__name__)
_collect_limiter = RateLimiter()
_META_IP_LIMIT = 120
_SUBMIT_IP_LIMIT = 30
_SUBMIT_TOKEN_LIMIT = 120
_PASSWORD_LIMIT = 10
_NICKNAME_MAX = 64


def _safe_audit(
    action: str,
    *,
    actor: str | None = None,
    target: str | None = None,
    detail: str | None = None,
) -> None:
    try:
        pending_mod.audit(action, actor=actor, target=target, detail=detail)
    except Exception as exc:  # noqa: BLE001 - 审计失败不应破坏已完成的写操作
        log.warning("collection_audit_failed", action=action, error=str(exc))


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _clean_nickname(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = "".join(ch for ch in value.strip() if ch >= " " and ch not in "\r\n\t")
    return cleaned[:_NICKNAME_MAX].strip()


def _public_meta(meta: dict[str, Any]) -> dict[str, Any]:
    max_files, max_file_mb, max_total_mb, _, _ = limits()
    link_cap = meta.get("max_total_mb")
    if isinstance(link_cap, int) and link_cap > 0:
        max_total_mb = link_cap if max_total_mb == 0 else min(max_total_mb, link_cap)
    remaining_submissions: int | None = None
    if isinstance(meta.get("max_submissions"), int) and meta["max_submissions"] > 0:
        remaining_submissions = max(
            0,
            int(meta["max_submissions"]) - int(meta.get("submission_count") or 0),
        )
    remaining_bytes: int | None = None
    if isinstance(link_cap, int) and link_cap > 0:
        remaining_bytes = max(
            0,
            link_cap * 1024 * 1024 - int(meta.get("submitted_bytes") or 0),
        )
    return {
        "title": meta.get("title"),
        "hint": meta.get("hint"),
        "password_protected": bool(meta.get("password_protected")),
        "expires_at": meta.get("expires_at"),
        "allow_nickname": bool(meta.get("allow_nickname")),
        "max_files": max_files,
        "max_file_mb": max_file_mb,
        "max_total_mb": max_total_mb,
        "remaining_submissions": remaining_submissions,
        "remaining_bytes": remaining_bytes,
    }


@router.post("/collections")
def create_collection(body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    try:
        result = collection_repo.create_collection_link(
            body.get("thread_id"),
            title=body.get("title"),
            hint=body.get("hint"),
            expires_in=body.get("expires_in"),
            password=body.get("password"),
            max_submissions=body.get("max_submissions", collection_repo.DEFAULT_MAX_SUBMISSIONS),
            max_total_mb=body.get("max_total_mb", collection_repo.DEFAULT_MAX_TOTAL_MB),
            allow_nickname=body.get("allow_nickname", True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    _safe_audit("collection.create", actor=user, target=f"local_thread:{result['thread_id']}")
    return result


@router.get("/collections")
def list_collections(thread_id: int | None = None) -> dict:
    try:
        return collection_repo.list_collection_links(thread_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/collections/{token}")
def update_collection(token: str, body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    if "enabled" not in body:
        raise HTTPException(status_code=400, detail="enabled 为必填项")
    try:
        result = collection_repo.set_collection_enabled(token, body.get("enabled"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="收集链接不存在")
    _safe_audit(
        "collection.update",
        actor=user,
        target=f"local_thread:{result['thread_id']}",
        detail=f"enabled={result['enabled']}",
    )
    return result


@router.delete("/collections/{token}")
def delete_collection(token: str, user: str = Depends(require_user)) -> dict:
    if not collection_repo.delete_collection_link(token):
        raise HTTPException(status_code=404, detail="收集链接不存在")
    _safe_audit("collection.delete", actor=user, target="collection")
    return {"ok": True}


@router.post("/collections/bulk-delete")
def bulk_delete_collections(body: dict[str, Any], user: str = Depends(require_user)) -> dict:
    raw = body.get("tokens")
    if not isinstance(raw, list) or not raw:
        raise HTTPException(status_code=400, detail="tokens 必须是非空字符串数组")
    tokens: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > 256:
            raise HTTPException(status_code=400, detail="tokens 必须是非空字符串数组")
        if item not in seen:
            seen.add(item)
            tokens.append(item)
    if len(tokens) > 200:
        raise HTTPException(status_code=400, detail="一次最多操作 200 个收集链接")
    deleted = collection_repo.delete_collection_links(tokens)
    _safe_audit(
        "collection.bulk.delete",
        actor=user,
        target=f"{len(tokens)} collections",
        detail=f"deleted={deleted}",
    )
    return {"ok": True, "deleted": deleted}


@public_router.get("/collect/{token}")
def public_collection(
    token: str,
    request: Request,
    x_collect_password: str | None = Header(None, alias="X-Collect-Password"),
) -> dict:
    ip = _client_ip(request)
    if not _collect_limiter.allow(f"collect:meta:ip:{ip}", _META_IP_LIMIT, 60.0):
        raise HTTPException(status_code=429, detail="访问过于频繁，请稍后再试")
    if x_collect_password is not None and not _collect_limiter.allow(
        f"collect:pw:{token}:{ip}", _PASSWORD_LIMIT, 60.0
    ):
        raise HTTPException(status_code=429, detail="密码尝试过多，请稍后再试")
    try:
        meta = collection_repo.resolve_public_collection(token, x_collect_password)
    except collection_repo.CollectionLocked as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except collection_repo.CollectionFull as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    if meta is None:
        raise HTTPException(status_code=404, detail="收集链接不存在或不可用")
    return _public_meta(meta)


@public_router.post("/collect/{token}")
async def submit_collection(
    token: str,
    request: Request,
    text: str = Form(""),
    nickname: str = Form(""),
    files: list[UploadFile] | None = File(None),
    x_collect_password: str | None = Header(None, alias="X-Collect-Password"),
) -> dict:
    ip = _client_ip(request)
    if not _collect_limiter.allow(f"collect:submit:ip:{ip}", _SUBMIT_IP_LIMIT, 60.0):
        raise HTTPException(status_code=429, detail="提交过于频繁，请稍后再试")
    if not _collect_limiter.allow(f"collect:submit:token:{token}", _SUBMIT_TOKEN_LIMIT, 60.0):
        raise HTTPException(status_code=429, detail="提交过于频繁，请稍后再试")
    if x_collect_password is not None and not _collect_limiter.allow(
        f"collect:pw:{token}:{ip}", _PASSWORD_LIMIT, 60.0
    ):
        raise HTTPException(status_code=429, detail="密码尝试过多，请稍后再试")

    text = (text or "").strip()
    if len(text) > MAX_TEXT:
        raise HTTPException(status_code=400, detail="文本内容过长")
    uploads = files or []
    if not text and not uploads:
        raise HTTPException(status_code=400, detail="请输入内容或选择附件")

    try:
        meta = collection_repo.resolve_public_collection(token, x_collect_password)
    except collection_repo.CollectionLocked as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except collection_repo.CollectionFull as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    if meta is None:
        raise HTTPException(status_code=404, detail="收集链接不存在或不可用")

    author = _clean_nickname(nickname) if meta["allow_nickname"] else ""
    remaining_bytes: int | None = None
    link_cap = meta.get("max_total_mb")
    if isinstance(link_cap, int) and link_cap > 0:
        remaining_bytes = max(0, link_cap * 1024 * 1024 - int(meta.get("submitted_bytes") or 0))

    saved_paths: list[Path] = []
    try:
        rows, saved_paths, byte_count = await save_thread_uploads(
            meta["thread_id"], uploads, max_total_bytes_limit=remaining_bytes
        )
        try:
            result = collection_repo.commit_collection_submission(
                token,
                password=x_collect_password,
                text=text or None,
                author=author,
                attachments=rows,
                byte_count=byte_count,
            )
        except collection_repo.CollectionLocked as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except collection_repo.CollectionFull as exc:
            raise HTTPException(status_code=410, detail=str(exc)) from exc
        except collection_repo.CollectionUnavailable as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if result is None:
            raise HTTPException(status_code=404, detail="收集链接不存在或不可用")
    except Exception:
        cleanup_paths(saved_paths)
        raise

    _safe_audit(
        "collection.submit",
        actor="public",
        target=f"local_thread:{result['thread_id']}",
        detail=f"files={len(rows)} bytes={byte_count}",
    )
    try:
        from vaultpup.web.ws import notify_all

        notify_all(
            {
                "type": "local-thread-message",
                "thread_id": result["thread_id"],
                "message_id": result["id"],
            }
        )
    except Exception:  # noqa: BLE001 - 推送失败不影响已提交内容
        pass
    return {"ok": True, "created_at": result["created_at"]}
