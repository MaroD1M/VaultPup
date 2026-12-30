from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from vaultpup.access import pending as pending_mod
from vaultpup.db import repository, share_repo
from vaultpup.db.models import Media, Message, ShareLink
from vaultpup.db.session import session_scope
from vaultpup.dto import MediaRef, MessageData
from vaultpup.runtime import trash_purge_tick
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.csrf import CSRFMiddleware
from vaultpup.web.settings_routes import router as settings_router

NOW = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)


def _create_message(
    tg_id: int,
    *,
    deleted_at: datetime | None = None,
    is_deleted: bool = False,
    with_media: bool = False,
) -> int:
    account = repository.ensure_account("bot", 0)
    message_id = repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=-1001,
            tg_message_id=tg_id,
            content_type="photo" if with_media else "text",
            text=f"message-{tg_id}",
            date=NOW,
            media=[MediaRef(kind="photo", file_name=f"{tg_id}.jpg")]
            if with_media
            else [],
        )
    )
    with session_scope() as db:
        message = db.get(Message, message_id)
        assert message is not None
        message.is_deleted = is_deleted
        message.deleted_at = deleted_at
    return message_id


def _attach_files(message_id: int, base: Path) -> tuple[Path, Path]:
    blob = base / f"{message_id}.bin"
    thumb = base / f"{message_id}.webp"
    blob.write_bytes(b"blob")
    thumb.write_bytes(b"thumb")
    with session_scope() as db:
        row = db.scalar(select(Media).where(Media.message_id == message_id))
        assert row is not None
        row.blob_path = str(blob)
        row.thumb_path = str(thumb)
        row.status = "ready"
    return blob, thumb


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(settings_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_trash_retention_setting_defaults_mask_export_and_import():
    svc = get_settings_service()
    assert svc.get_int("trash_retention_days") == 0
    assert svc.masked_settings()["trash_retention_days"] == 0
    assert svc.export_plain()["trash_retention_days"] == 0

    assert svc.import_plain({"trash_retention_days": "0"})["applied"] == [
        "trash_retention_days"
    ]
    assert svc.import_plain({"trash_retention_days": "3650"})["applied"] == [
        "trash_retention_days"
    ]
    assert svc.get_int("trash_retention_days") == 3650
    skipped = svc.import_plain(
        {"trash_retention_days": 3651, "trash_retention_days_extra": -1}
    )
    assert skipped["skipped"] == ["trash_retention_days", "trash_retention_days_extra"]
    assert svc.import_plain({"trash_retention_days": -1})["skipped"] == [
        "trash_retention_days"
    ]
    assert svc.get_int("trash_retention_days") == 3650


async def test_retention_zero_disables_auto_purge():
    message_id = _create_message(1, deleted_at=NOW - timedelta(days=30), is_deleted=True)
    svc = get_settings_service()
    svc.set_plain("trash_retention_days", "0")

    result = await trash_purge_tick(now=NOW)

    assert result is None
    assert repository.get_message(message_id) is not None
    assert pending_mod.list_audit(10, action="trash.auto_purge") == []


def test_retention_boundary_is_strictly_older_than_cutoff():
    older = _create_message(1, deleted_at=NOW - timedelta(days=8), is_deleted=True)
    just_older = _create_message(
        2, deleted_at=NOW - timedelta(days=7, seconds=1), is_deleted=True
    )
    exact = _create_message(3, deleted_at=NOW - timedelta(days=7), is_deleted=True)
    recent = _create_message(4, deleted_at=NOW - timedelta(days=1), is_deleted=True)
    active = _create_message(5, deleted_at=NOW - timedelta(days=30), is_deleted=False)

    dry_run = repository.purge_expired_trash(7, now=NOW, dry_run=True)
    assert dry_run["candidates"] == 2
    assert dry_run["purged"] == 0
    assert repository.get_message(older) is not None

    result = repository.purge_expired_trash(7, now=NOW)

    assert result["candidates"] == 2
    assert result["purged"] == 2
    assert result["failed"] == 0
    assert repository.get_message(older) is None
    assert repository.get_message(just_older) is None
    assert repository.get_message(exact) is not None
    assert repository.get_message(recent) is not None
    assert repository.get_message(active) is not None


async def test_auto_purge_removes_only_expired_files_and_shares(tmp_path):
    expired = _create_message(
        1, deleted_at=NOW - timedelta(days=4), is_deleted=True, with_media=True
    )
    unexpired = _create_message(
        2, deleted_at=NOW - timedelta(days=1), is_deleted=True, with_media=True
    )
    expired_blob, expired_thumb = _attach_files(expired, tmp_path)
    unexpired_blob, unexpired_thumb = _attach_files(unexpired, tmp_path)
    share = share_repo.create_share("message", expired)
    other_share = share_repo.create_share("message", unexpired)
    get_settings_service().set_plain("trash_retention_days", "3")

    result = await trash_purge_tick(now=NOW)

    assert result is not None
    assert result["candidates"] == 1
    assert result["purged"] == 1
    assert result["deleted_files"] == 2
    assert result["share_links"] == 1
    assert repository.get_message(expired) is None
    assert repository.get_message(unexpired) is not None
    assert expired_blob.exists() is False
    assert expired_thumb.exists() is False
    assert unexpired_blob.exists() is True
    assert unexpired_thumb.exists() is True
    with session_scope() as db:
        assert db.get(ShareLink, share["token"]) is None
        assert db.get(ShareLink, other_share["token"]) is not None
    rows = pending_mod.list_audit(10, action="trash.auto_purge")
    assert len(rows) == 1
    assert rows[0].actor == "system"
    assert "messages=1" in (rows[0].detail or "")
    assert "files=2" in (rows[0].detail or "")
    assert "shares=1" in (rows[0].detail or "")


def test_purge_expired_keeps_files_referenced_by_other_messages(tmp_path):
    expired = _create_message(
        1, deleted_at=NOW - timedelta(days=4), is_deleted=True, with_media=True
    )
    active = _create_message(2, is_deleted=False, with_media=True)
    blob, thumb = _attach_files(expired, tmp_path)
    with session_scope() as db:
        row = db.scalar(select(Media).where(Media.message_id == active))
        assert row is not None
        row.blob_path = str(blob)
        row.thumb_path = str(thumb)
        row.status = "ready"

    result = repository.purge_expired_trash(3, now=NOW)

    assert result["purged"] == 1
    assert result["deleted_files"] == 0
    assert repository.get_message(expired) is None
    assert repository.get_message(active) is not None
    assert blob.exists() is True
    assert thumb.exists() is True


def test_purge_expired_continues_after_single_failure(monkeypatch):
    first = _create_message(1, deleted_at=NOW - timedelta(days=4), is_deleted=True)
    second = _create_message(2, deleted_at=NOW - timedelta(days=4), is_deleted=True)
    original = repository.purge_message

    def flaky(message_id: int):
        if message_id == first:
            raise RuntimeError("boom")
        return original(message_id)

    monkeypatch.setattr(repository, "purge_message", flaky)

    result = repository.purge_expired_trash(3, now=NOW)

    assert result["candidates"] == 2
    assert result["purged"] == 1
    assert result["failed"] == 1
    assert repository.get_message(first) is not None
    assert repository.get_message(second) is None


def test_manual_trash_purge_preview_confirm_and_audit():
    expired = _create_message(1, deleted_at=NOW - timedelta(days=10), is_deleted=True)
    get_settings_service().set_plain("trash_retention_days", "7")
    client = _client()

    preview = client.get("/api/settings/trash/purge/preview")
    assert preview.status_code == 200
    assert preview.json()["candidates"] == 1
    assert preview.json()["dry_run"] is True
    assert repository.get_message(expired) is not None

    bad_dry_run = client.post("/api/settings/trash/purge", json={"dry_run": "yes"})
    assert bad_dry_run.status_code == 400

    no_confirm = client.post("/api/settings/trash/purge", json={"dry_run": False})
    assert no_confirm.status_code == 400
    assert repository.get_message(expired) is not None

    dry_run = client.post("/api/settings/trash/purge", json={"dry_run": True})
    assert dry_run.status_code == 200
    assert dry_run.json()["candidates"] == 1
    assert repository.get_message(expired) is not None

    purged = client.post(
        "/api/settings/trash/purge",
        json={"dry_run": False, "confirm": "PURGE"},
    )
    assert purged.status_code == 200
    assert purged.json()["purged"] == 1
    assert repository.get_message(expired) is None
    rows = pending_mod.list_audit(10, action="trash.manual_purge")
    assert len(rows) == 1
    assert rows[0].actor == "tester"


def test_manual_trash_purge_requires_authenticated_user():
    app = FastAPI()
    app.include_router(settings_router)
    client = TestClient(app)

    response = client.get("/api/settings/trash/purge/preview")

    assert response.status_code in (401, 403)


def test_manual_trash_purge_requires_csrf_header():
    app = FastAPI()
    app.add_middleware(CSRFMiddleware)
    app.include_router(settings_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    page = client.get("/api/settings/trash/purge/preview")
    assert page.status_code == 200
    token = client.cookies.get("vaultpup_csrf")
    assert token

    blocked = client.post("/api/settings/trash/purge", json={"dry_run": True})
    assert blocked.status_code == 403

    allowed = client.post(
        "/api/settings/trash/purge",
        json={"dry_run": True},
        headers={"X-CSRF-Token": token},
    )
    assert allowed.status_code == 200


def test_local_content_auto_purge_removes_files_and_links(tmp_path):
    from vaultpup.db import local_trash
    from vaultpup.db.models import (
        LocalReply,
        LocalThread,
        LocalThreadAttachment,
        LocalThreadMessage,
    )

    attachment_file = tmp_path / "local.bin"
    attachment_file.write_bytes(b"local")
    reply_message_id = _create_message(99, is_deleted=False)
    with session_scope() as db:
        thread = LocalThread(
            title="过期会话",
            is_deleted=True,
            deleted_at=NOW - timedelta(days=4),
        )
        db.add(thread)
        db.flush()
        message = LocalThreadMessage(
            thread_id=thread.id,
            text="旧本地消息",
            is_deleted=True,
            deleted_at=NOW - timedelta(days=4),
        )
        db.add(message)
        db.flush()
        db.add(
            LocalThreadAttachment(
                message_id=message.id,
                file_name="local.bin",
                storage_path=str(attachment_file),
            )
        )
        active_thread = LocalThread(title="活跃会话")
        db.add(active_thread)
        db.flush()
        active_message = LocalThreadMessage(
            thread_id=active_thread.id,
            text="保留",
        )
        db.add(active_message)
        db.flush()
        reply = LocalReply(
            message_id=reply_message_id,
            text="旧本地回复",
            is_deleted=True,
            deleted_at=NOW - timedelta(days=4),
        )
        db.add(reply)
        db.flush()
        thread_id = thread.id
        active_thread_id = active_thread.id

    preview = repository.purge_expired_trash(3, now=NOW, dry_run=True)
    assert preview["local_candidates"] == 2
    assert repository.purge_expired_trash(3, now=NOW, dry_run=True)["candidates"] >= 2

    result = repository.purge_expired_trash(3, now=NOW)

    assert result["local_purged"] == 2
    assert result["purged"] == 2
    assert result["deleted_files"] == 1
    assert not attachment_file.exists()
    with session_scope() as db:
        from vaultpup.db.models import LocalThread as LT

        assert db.get(LT, thread_id) is None
        assert db.get(LT, active_thread_id) is not None
        assert local_trash.list_local_trash() == []


def test_local_trash_pagination_kind_and_keyword():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vaultpup.db.models import LocalThread, LocalThreadMessage
    from vaultpup.web.local_routes import router as local_router

    client_app = FastAPI()
    client_app.include_router(local_router)
    client_app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(client_app)

    with session_scope() as db:
        thread = LocalThread(title="分页会话")
        db.add(thread)
        db.flush()
        thread_id = thread.id
        for index in range(3):
            db.add(
                LocalThreadMessage(
                    thread_id=thread_id,
                    text=f"分页关键词 {index}",
                    is_deleted=True,
                    deleted_at=NOW,
                )
            )
        db.add(
            LocalThreadMessage(
                thread_id=thread_id,
                text="另一个内容",
                is_deleted=True,
                deleted_at=NOW,
            )
        )

    first = client.get("/api/trash/local", params={"limit": 2}).json()
    assert len(first["items"]) == 2
    assert first["next_offset"] == 2
    second = client.get(
        "/api/trash/local", params={"limit": 2, "offset": first["next_offset"]}
    ).json()
    assert len(second["items"]) == 2
    assert second["next_offset"] is None

    filtered = client.get(
        "/api/trash/local",
        params={"kind": "local_message", "q": "分页关键词"},
    ).json()
    assert len(filtered["items"]) == 3
    assert all("分页关键词" in (item["text"] or "") for item in filtered["items"])

    no_match = client.get(
        "/api/trash/local", params={"kind": "local_message", "q": "不存在"}
    ).json()
    assert no_match["items"] == []
