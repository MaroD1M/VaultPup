"""头像缓存：迁移、仓储、入库入队、worker 抓取/缩略图、只读 API。"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from vaultpup.config import get_settings
from vaultpup.db import avatars, migrate, repository
from vaultpup.dto import MessageData
from vaultpup.ingest import bot_ingest
from vaultpup.media import avatars as avatar_service
from vaultpup.sync import queue, worker
from vaultpup.web.serialize import message_dict


async def _answer(*_args, **_kwargs):
    return None


def _reset_db(monkeypatch, data_dir: Path) -> Path:
    monkeypatch.setenv("VAULTPUP_DATA_DIR", str(data_dir))

    from vaultpup.db import session as session_mod
    from vaultpup.settings import service as service_mod

    get_settings.cache_clear()
    service_mod.get_settings_service.cache_clear()
    if session_mod._engine is not None:
        session_mod._engine.dispose()
    session_mod._engine = None
    session_mod._SessionLocal = None

    db_path = data_dir / "db" / "vaultpup.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def _png(path: Path, size: tuple[int, int] = (240, 160)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (20, 110, 180)).save(path)


# --------------------------------------------------------------- migration


def test_alembic_0010_creates_avatars_with_unique_kind_tg(tmp_path, monkeypatch):
    db_path = _reset_db(monkeypatch, tmp_path / "fresh_avatars")
    migrate.upgrade()

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        columns = {row[1] for row in conn.execute("PRAGMA table_info(avatars)")}
        conn.execute(
            "INSERT INTO avatars (kind, tg_id, status, created_at, updated_at) "
            "VALUES ('chat', 1, 'pending', '2026-01-01', '2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO avatars (kind, tg_id, status, created_at, updated_at) "
                "VALUES ('chat', 1, 'pending', '2026-01-01', '2026-01-01')"
            )

    assert "avatars" in tables
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert version == head
    assert {
        "kind",
        "tg_id",
        "file_unique_id",
        "blob_path",
        "thumb_path",
        "mime",
        "size",
        "fetched_at",
        "expires_at",
        "status",
        "error",
    } <= columns


# -------------------------------------------------------------- repository


def test_repository_upsert_fail_and_expire():
    now = datetime.now(timezone.utc)
    avatars.upsert("chat", 42, status="pending")
    row = avatars.get("chat", 42)
    assert row is not None and row.status == "pending"

    avatars.mark_ready(
        "chat",
        42,
        file_unique_id="u42",
        blob_path="/tmp/blob.jpg",
        thumb_path="/tmp/thumb.webp",
        mime="image/jpeg",
        size=123,
        now=now,
    )
    row = avatars.get("chat", 42)
    assert row.status == "ready"
    assert row.file_unique_id == "u42"
    assert avatars.is_fresh(row, now=now + timedelta(days=1))

    assert avatars.expire(now + timedelta(days=8)) == 1
    row = avatars.get("chat", 42)
    assert row.status == "expired"
    assert not avatars.is_fresh(row)

    avatars.fail("user", 7, "boom")
    failed = avatars.get("user", 7)
    assert failed.status == "failed"
    assert "boom" in failed.error


# --------------------------------------------------------------- ingest


def _message(**overrides):
    base = dict(
        chat=SimpleNamespace(id=2, type="private", username=None, title=None),
        message_id=1,
        from_user=SimpleNamespace(id=7, full_name="Alice", username="alice"),
        date=None,
        text="hello",
        caption=None,
        entities=None,
        caption_entities=None,
        forward_origin=None,
        media_group_id=None,
        reply_to_message=None,
        message_thread_id=None,
        is_topic_message=False,
        has_media_spoiler=False,
        answer=_answer,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_ingest_enqueues_chat_and_user_avatars_deduped():
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("open")

    message = _message()
    assert asyncio.run(bot_ingest.process_message(message))["decision"] == "allow"

    jobs = [j for j in queue.list_jobs() if j.type == "avatar"]
    assert {j.payload_json["kind"] for j in jobs} == {"chat", "user"}
    assert {j.dedup_key for j in jobs} == {"avatar:chat:2", "avatar:user:7"}

    asyncio.run(bot_ingest.process_message(message))
    assert len([j for j in queue.list_jobs() if j.type == "avatar"]) == 2


def test_denied_source_does_not_enqueue_avatar_jobs():
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("personal")
    message = _message(message_id=3)
    assert asyncio.run(bot_ingest.process_message(message))["decision"] == "deny"
    assert [j for j in queue.list_jobs() if j.type == "avatar"] == []


def test_backfill_distinct_source_chats_skips_denied():
    from vaultpup.db.models import AccessRule
    from vaultpup.db.session import session_scope
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("open")
    account = repository.ensure_account("bot", 0)
    for message_id, chat_id, chat_type in (
        (1, 10, "private"),
        (2, 10, "private"),
        (3, -100, "group"),
    ):
        repository.upsert_message(
            MessageData(
                account_id=account,
                source="forward",
                tg_chat_id=chat_id,
                tg_message_id=message_id,
                sender_id=7,
                content_type="text",
                text="x",
                chat_type=chat_type,
            )
        )
    with session_scope() as db:
        db.add(
            AccessRule(
                kind="group",
                tg_id=-100,
                action="deny",
                scope="ingest",
            )
        )

    assert avatar_service.backfill_source_chats() == 1
    keys = {j.dedup_key for j in queue.list_jobs() if j.type == "avatar"}
    assert keys == {"avatar:chat:10"}

    # 再次对账不产生重复任务。
    avatar_service.reconcile()
    assert len([j for j in queue.list_jobs() if j.type == "avatar"]) == 1


# --------------------------------------------------------------- worker


class _ChatPhotoBot:
    def __init__(self, src: Path, *, no_photo: bool = False, error: str | None = None):
        self.src = src
        self.no_photo = no_photo
        self.error = error
        self.calls: list[tuple[str, int]] = []

    async def get_chat(self, chat_id: int):
        self.calls.append(("get_chat", chat_id))
        if self.error:
            raise RuntimeError(self.error)
        photo = None
        if not self.no_photo:
            photo = SimpleNamespace(
                big_file_id="big", big_file_unique_id="uniq-big"
            )
        return SimpleNamespace(photo=photo)

    async def get_user_profile_photos(self, user_id: int, limit: int | None = None):
        self.calls.append(("get_user_profile_photos", user_id))
        if self.no_photo:
            return SimpleNamespace(photos=[])
        return SimpleNamespace(
            photos=[
                [
                    SimpleNamespace(
                        file_id="small",
                        file_unique_id="uniq-small",
                        width=64,
                        height=64,
                        file_size=100,
                    ),
                    SimpleNamespace(
                        file_id="big",
                        file_unique_id="uniq-big",
                        width=640,
                        height=640,
                        file_size=1000,
                    ),
                ]
            ]
        )

    async def get_file(self, file_id: str):
        return SimpleNamespace(file_path=str(self.src))


def _patch_bot(monkeypatch, bot) -> None:
    async def fake_get_bot():
        return bot

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)


def test_worker_fetches_chat_avatar_and_builds_128_webp(tmp_path, monkeypatch):
    src = tmp_path / "avatar.png"
    _png(src)
    bot = _ChatPhotoBot(src)
    _patch_bot(monkeypatch, bot)

    asyncio.run(worker._handle("avatar", {"kind": "chat", "tg_id": -1001}))

    row = avatars.get("chat", -1001)
    assert row is not None and row.status == "ready"
    assert row.file_unique_id == "uniq-big"
    assert row.blob_path and Path(row.blob_path).is_file()
    assert Path(row.blob_path).parent.name == "avatars"
    assert row.thumb_path and Path(row.thumb_path).is_file()
    thumb = Path(row.thumb_path)
    assert thumb.parent.name == "avatars"
    assert thumb.suffix == ".webp"
    with Image.open(thumb) as image:
        assert max(image.size) <= 128
    assert ("get_chat", -1001) in bot.calls


def test_worker_user_falls_back_to_profile_photos(tmp_path, monkeypatch):
    src = tmp_path / "user.png"
    _png(src)
    bot = _ChatPhotoBot(src, no_photo=True)
    # 私聊 get_chat 无头像时走 getUserProfilePhotos；这里让其返回照片。
    async def photos(user_id: int, limit: int | None = None):
        bot.calls.append(("get_user_profile_photos", user_id))
        return SimpleNamespace(
            photos=[[SimpleNamespace(file_id="p", file_unique_id="pu", width=100, height=100)]]
        )

    bot.get_user_profile_photos = photos  # type: ignore[assignment]
    _patch_bot(monkeypatch, bot)

    asyncio.run(worker._handle("avatar", {"kind": "chat", "tg_id": 77}))

    row = avatars.get("chat", 77)
    assert row is not None and row.status == "ready"
    assert ("get_user_profile_photos", 77) in bot.calls


def test_worker_failure_marks_failed(tmp_path, monkeypatch):
    _patch_bot(monkeypatch, _ChatPhotoBot(tmp_path / "missing.png", error="boom"))

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(worker._handle("avatar", {"kind": "chat", "tg_id": -5}))

    row = avatars.get("chat", -5)
    assert row is not None and row.status == "failed"
    assert row.error and "boom" in row.error


# ------------------------------------------------------------------ API


def _client() -> TestClient:
    from vaultpup.web.auth import require_user
    from vaultpup.web.avatar_routes import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_api_serves_thumb_then_blob_and_404(tmp_path):
    media = get_settings().media_dir / "avatars"
    media.mkdir(parents=True, exist_ok=True)
    thumb = media / "thumb.webp"
    thumb.write_bytes(b"THUMB-WEBP")
    blob = media / "blob.jpg"
    blob.write_bytes(b"JPEG-BLOB")

    avatars.mark_ready(
        "chat",
        100,
        file_unique_id="u100",
        blob_path=str(blob),
        thumb_path=str(thumb),
        mime="image/jpeg",
        size=blob.stat().st_size,
    )
    avatars.mark_ready(
        "user",
        101,
        file_unique_id="u101",
        blob_path=str(blob),
        thumb_path=None,
        mime="image/jpeg",
        size=blob.stat().st_size,
    )
    avatars.upsert("user", 102, status="pending")

    client = _client()

    resp = client.get("/api/avatars/chat/100")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/webp")
    assert "max-age=" in resp.headers["cache-control"]
    assert resp.content == b"THUMB-WEBP"

    resp = client.get("/api/avatars/user/101")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert resp.content == b"JPEG-BLOB"

    assert client.get("/api/avatars/user/102").status_code == 404
    assert client.get("/api/avatars/user/999").status_code == 404
    assert client.get("/api/avatars/nope/1").status_code == 404


# -------------------------------------------------------------- serialize


def test_message_serialization_includes_sender_id():
    account = repository.ensure_account("bot", 0)
    message_id = repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=1,
            sender_id=777,
            content_type="text",
            text="hi",
        )
    )
    row = repository.get_message(message_id)
    assert row is not None
    assert message_dict(row)["sender_id"] == 777
