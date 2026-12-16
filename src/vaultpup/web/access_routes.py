"""访问控制 API：模式、规则、待审批、审计。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select

from vaultpup.access import pending as pending_mod
from vaultpup.db.models import Chat, Message
from vaultpup.db.session import session_scope
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/access", dependencies=[Depends(require_user)])


def _req(r) -> dict:
    return {
        "id": r.id, "kind": r.kind, "tg_id": r.tg_id, "username": r.username,
        "title": r.title, "sample_message_id": r.sample_message_id,
        "first_seen": r.first_seen, "last_seen": r.last_seen, "status": r.status,
    }


_BATCH_SIZE = 400


def _chunks(values: list, size: int = _BATCH_SIZE):
    for index in range(0, len(values), size):
        yield values[index:index + size]


def _resolve_rule_meta(rows) -> dict[int, dict]:
    chat_ids = sorted({r.tg_id for r in rows if r.tg_id is not None})
    usernames = sorted({r.username.lower() for r in rows if r.username})
    user_ids = sorted({
        r.tg_id for r in rows if r.kind == "user" and r.tg_id is not None
    })
    chats_by_id: dict[int, Chat] = {}
    chats_by_username: dict[str, Chat] = {}
    sender_names: dict[int, str] = {}
    with session_scope() as db:
        for chunk in _chunks(chat_ids):
            for chat in db.scalars(
                select(Chat).where(Chat.tg_chat_id.in_(chunk)).order_by(Chat.id)
            ):
                chats_by_id.setdefault(chat.tg_chat_id, chat)
        for chunk in _chunks(usernames):
            for chat in db.scalars(
                select(Chat)
                .where(func.lower(Chat.username).in_(chunk))
                .order_by(Chat.id)
            ):
                if chat.username:
                    chats_by_username.setdefault(chat.username.lower(), chat)
        for chunk in _chunks(user_ids):
            ranked = (
                select(
                    Message.sender_id,
                    Message.sender_name,
                    func.row_number().over(
                        partition_by=Message.sender_id,
                        order_by=(Message.date.desc(), Message.id.desc()),
                    ).label("rank"),
                )
                .where(Message.sender_id.in_(chunk))
                .subquery()
            )
            for sender_id, sender_name in db.execute(
                select(ranked.c.sender_id, ranked.c.sender_name)
                .where(ranked.c.rank == 1)
            ):
                if sender_name:
                    sender_names[sender_id] = sender_name

    meta: dict[int, dict] = {}
    for r in rows:
        rule_chat: Chat | None = chats_by_id.get(r.tg_id) if r.tg_id is not None else None
        if rule_chat is None and r.username:
            rule_chat = chats_by_username.get(r.username.lower())
        resolved_username = rule_chat.username if rule_chat is not None else None
        username = r.username or resolved_username
        avatar_kind = "user" if r.kind == "user" else "chat"
        avatar_id = r.tg_id
        if avatar_id is None and rule_chat is not None:
            avatar_id = rule_chat.tg_chat_id
        if r.title:
            display_name = r.title
        elif r.username:
            display_name = r.username
        elif avatar_kind == "user":
            display_name = (
                sender_names.get(r.tg_id)
                or (rule_chat.title if rule_chat is not None else None)
                or resolved_username
            )
        else:
            display_name = (
                (rule_chat.title if rule_chat is not None else None) or resolved_username
            )
        if not display_name:
            prefix = "user" if avatar_kind == "user" else "chat"
            if r.tg_id is not None:
                display_name = f"{prefix} #{r.tg_id}"
            elif username:
                display_name = f"{prefix} @{username.lstrip('@')}"
            else:
                display_name = f"{prefix} #?"
        meta[r.id] = {
            "display_name": display_name,
            "avatar_kind": avatar_kind,
            "avatar_id": avatar_id,
            "username": username,
        }
    return meta


def _rule(r, meta: dict | None = None) -> dict:
    extra = meta or {}
    return {
        "id": r.id, "kind": r.kind, "tg_id": r.tg_id,
        "username": extra.get("username", r.username),
        "action": r.action, "scope": r.scope, "title": r.title,
        "display_name": extra.get("display_name"),
        "avatar_kind": extra.get(
            "avatar_kind", "user" if r.kind == "user" else "chat"
        ),
        "avatar_id": extra.get("avatar_id", r.tg_id),
        "created_at": r.created_at,
    }


@router.get("/mode")
def get_mode() -> dict:
    return {"mode": get_settings_service().get_access_mode()}


@router.put("/mode")
def set_mode(body: dict) -> dict:
    try:
        get_settings_service().set_access_mode(body.get("mode", ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"mode": get_settings_service().get_access_mode()}


@router.get("/rules")
def rules() -> dict:
    rows = pending_mod.list_rules()
    meta = _resolve_rule_meta(rows)
    return {"items": [_rule(r, meta.get(r.id)) for r in rows]}


@router.post("/rules")
def add_rule(body: dict, user: str = Depends(require_user)) -> dict:
    if not body.get("kind") or body.get("action") not in ("allow", "deny"):
        raise HTTPException(status_code=400, detail="kind/action 非法")
    rid = pending_mod.add_rule(
        body["kind"], body.get("tg_id"), body["action"],
        scope=body.get("scope", "ingest"), username=body.get("username"),
        title=body.get("title"), actor=user,
    )
    return {"id": rid}


@router.post("/rules/from-message/{message_id}")
def allow_message_source(message_id: int, user: str = Depends(require_user)) -> dict:
    """把某条已归档消息的来源聊天加入 allowlist。"""
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None:
            raise HTTPException(status_code=404, detail="消息不存在")
        chat = db.scalar(
            select(Chat).where(
                Chat.account_id == message.account_id,
                Chat.tg_chat_id == message.tg_chat_id,
            )
        )
        if chat is not None and chat.type in ("channel", "group", "supergroup"):
            kind = "channel" if chat.type == "channel" else "group"
        else:
            kind = "user"
        tg_id = message.tg_chat_id
        username = chat.username if chat is not None else None
        title = chat.title if chat is not None else None
    rule_id = pending_mod.add_rule(
        kind, tg_id, "allow", username=username, title=title, actor=user
    )
    return {"id": rule_id, "kind": kind, "tg_id": tg_id, "title": title}


@router.delete("/rules/{rule_id}")
def remove_rule(rule_id: int, user: str = Depends(require_user)) -> dict:
    if not pending_mod.delete_rule(rule_id, actor=user):
        raise HTTPException(status_code=404, detail="规则不存在")
    return {"ok": True}


@router.get("/pending")
def pending_list() -> dict:
    return {"items": [_req(r) for r in pending_mod.list_pending()]}


@router.post("/pending/{pending_id}/approve")
def approve(pending_id: int, user: str = Depends(require_user)) -> dict:
    if not pending_mod.approve(pending_id, actor=user):
        raise HTTPException(status_code=404, detail="待审批项不存在")
    return {"ok": True}


@router.post("/pending/{pending_id}/deny")
def deny(pending_id: int, user: str = Depends(require_user)) -> dict:
    if not pending_mod.deny(pending_id, actor=user):
        raise HTTPException(status_code=404, detail="待审批项不存在")
    return {"ok": True}


@router.get("/audit")
def audit(
    q: str | None = None, action: str | None = None, actor: str | None = None,
    category: str | None = None, since: str | None = None, until: str | None = None,
    limit: int = 200, offset: int = 0,
) -> dict:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    rows, total = pending_mod.list_audit_page(
        limit,
        offset=offset,
        q=q,
        action=action,
        actor=actor,
        category=category,
        since=since,
        until=until,
    )
    items = [
        {"id": a.id, "action": a.action, "actor": a.actor, "target": a.target,
         "detail": a.detail, "created_at": a.created_at}
        for a in rows
    ]
    next_offset = offset + len(items)
    return {
        "items": items,
        "total": total,
        "next_offset": next_offset if next_offset < total else None,
    }


def _csv_safe(value: object) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{text}"
    return text


@router.get("/audit/export")
def export_audit(
    q: str | None = None, action: str | None = None, actor: str | None = None,
    category: str | None = None, since: str | None = None, until: str | None = None,
    limit: int = 5000,
) -> Response:
    limit = max(1, min(limit, 5000))
    rows, _total = pending_mod.list_audit_page(
        limit,
        offset=0,
        q=q,
        action=action,
        actor=actor,
        category=category,
        since=since,
        until=until,
    )
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["created_at", "actor", "action", "target", "detail"])
    for row in rows:
        writer.writerow([
            _csv_safe(row.created_at.isoformat() if row.created_at else ""),
            _csv_safe(row.actor),
            _csv_safe(row.action),
            _csv_safe(row.target),
            _csv_safe(row.detail),
        ])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="vaultpup-audit-{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
