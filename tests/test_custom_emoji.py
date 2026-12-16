"""自定义表情：迁移、入库入队、worker 下载/缩略图、只读 API。"""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, inspect

from vaultpup.config import get_settings
from vaultpup.db import custom_emojis, migrate
from vaultpup.ingest import bot_ingest
from vaultpup.sync import queue, worker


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


def _table_columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_alembic_0003_creates_custom_emojis(tmp_path, monkeypatch):
    db_path = _reset_db(monkeypatch, tmp_path / "fresh_ce")
    migrate.upgrade()

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]

    assert "custom_emojis" in tables
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert version == head
    assert {
        "custom_emoji_id",
        "blob_path",
        "thumb_path",
        "mime",
        "status",
        "error",
        "created_at",
    } <= _table_columns(db_path, "custom_emojis")


def test_ensure_columns_upgrades_partial_custom_emojis(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy_ce.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE custom_emojis (custom_emoji_id TEXT PRIMARY KEY)"
        )

    migrate._ensure_columns(engine)

    columns = {col["name"] for col in inspect(engine).get_columns("custom_emojis")}
    assert {"blob_path", "thumb_path", "mime", "status", "error"} <= columns
    engine.dispose()


# --------------------------------------------------------------- ingest


def _entity(custom_emoji_id: str):
    return SimpleNamespace(
        type="custom_emoji", offset=0, length=2, custom_emoji_id=custom_emoji_id
    )


def _message(**overrides):
    base = dict(
        chat=SimpleNamespace(id=2, type="private", username=None, title=None),
        message_id=1,
        from_user=SimpleNamespace(id=7, full_name="A", username="a"),
        date=None,
        text=None,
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


def test_process_message_enqueues_custom_emoji_deduped():
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("open")

    # 同一 id 同时出现在正文与说明实体中，只应入队一次。
    message = _message(
        text="hi",
        entities=[_entity("ce-1")],
        caption_entities=[_entity("ce-1")],
    )
    result = asyncio.run(bot_ingest.process_message(message))
    assert result["decision"] == "allow"

    jobs = [j for j in queue.list_jobs() if j.type == "custom_emoji"]
    assert len(jobs) == 1
    assert jobs[0].payload_json == {"custom_emoji_id": "ce-1"}
    row = custom_emojis.get("ce-1")
    assert row is not None and row.status == "pending"

    # 重复入库不应产生重复任务。
    asyncio.run(bot_ingest.process_message(message))
    assert len([j for j in queue.list_jobs() if j.type == "custom_emoji"]) == 1


def test_process_media_group_collects_caption_entities():
    from vaultpup.settings.service import get_settings_service

    get_settings_service().set_access_mode("open")

    first = _message(
        message_id=1,
        media_group_id="g1",
        photo=[
            SimpleNamespace(
                file_id="f1", file_unique_id="u1", width=10, height=10, file_size=1
            )
        ],
        entities=[_entity("ce-group-1")],
    )
    second = _message(
        message_id=2,
        media_group_id="g1",
        photo=[
            SimpleNamespace(
                file_id="f2", file_unique_id="u2", width=10, height=10, file_size=1
            )
        ],
        caption="cap",
        caption_entities=[_entity("ce-group-2")],
    )

    result = asyncio.run(bot_ingest.process_media_group([first, second]))
    assert result["decision"] == "allow"

    ids = {
        j.payload_json["custom_emoji_id"]
        for j in queue.list_jobs()
        if j.type == "custom_emoji"
    }
    assert ids == {"ce-group-1", "ce-group-2"}


# --------------------------------------------------------------- worker


def _png(path: Path, size: tuple[int, int] = (120, 90)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (10, 120, 60)).save(path)


class _FakeBot:
    def __init__(self, file_path: Path, *, error: str | None = None):
        self.file_path = file_path
        self.error = error

    async def get_custom_emoji_stickers(self, custom_emoji_ids):
        if self.error:
            raise RuntimeError(self.error)
        return [
            SimpleNamespace(
                file_id="ce-file",
                file_unique_id="ce-unique",
                is_animated=False,
                is_video=False,
                width=100,
                height=100,
            )
        ]

    async def get_file(self, file_id: str):
        return SimpleNamespace(file_path=str(self.file_path))


def _patch_bot(monkeypatch, bot) -> None:
    async def fake_get_bot():
        return bot

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)


def test_worker_downloads_and_builds_safe_thumb(tmp_path, monkeypatch):
    src = tmp_path / "emoji.png"
    _png(src)
    _patch_bot(monkeypatch, _FakeBot(src))

    cid = "../evil/id:1"
    asyncio.run(worker._handle("custom_emoji", {"custom_emoji_id": cid}))

    row = custom_emojis.get(cid)
    assert row is not None and row.status == "ready"
    assert row.mime == "image/webp"
    assert row.blob_path and Path(row.blob_path).is_file()
    assert Path(row.blob_path).parent.name == "blobs"
    assert row.thumb_path and Path(row.thumb_path).is_file()
    thumb = Path(row.thumb_path)
    assert thumb.parent.name == "custom_emojis"
    assert thumb.name == f"{hashlib.sha256(cid.encode()).hexdigest()}.webp"
    assert ".." not in thumb.name and "evil" not in thumb.name


def test_worker_failure_marks_failed_and_raises(tmp_path, monkeypatch):
    _patch_bot(monkeypatch, _FakeBot(tmp_path / "missing.png", error="boom"))

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(worker._handle("custom_emoji", {"custom_emoji_id": "ce-bad"}))

    row = custom_emojis.get("ce-bad")
    assert row is not None and row.status == "failed"
    assert row.error and "boom" in row.error


def test_worker_missing_api_marks_failed(monkeypatch):
    class _NoApiBot:
        pass

    _patch_bot(monkeypatch, _NoApiBot())

    with pytest.raises(RuntimeError, match="get_custom_emoji_stickers"):
        asyncio.run(worker._handle("custom_emoji", {"custom_emoji_id": "ce-noapi"}))

    row = custom_emojis.get("ce-noapi")
    assert row is not None and row.status == "failed"


def test_worker_skips_already_ready(monkeypatch):
    custom_emojis.ensure_job("ce-ready")
    custom_emojis.mark_ready("ce-ready", "/tmp/blob", "/tmp/thumb", "image/webp")

    class _ExplodingBot:
        async def get_custom_emoji_stickers(self, custom_emoji_ids):
            raise AssertionError("ready 项不应再次下载")

    _patch_bot(monkeypatch, _ExplodingBot())
    asyncio.run(worker._handle("custom_emoji", {"custom_emoji_id": "ce-ready"}))
    assert custom_emojis.get("ce-ready").status == "ready"


# ------------------------------------------------------------------ API


def _client() -> TestClient:
    from vaultpup.web.auth import require_user
    from vaultpup.web.custom_emoji_routes import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_api_serves_thumb_then_blob_and_404(tmp_path):
    media = get_settings().media_dir / "custom_emojis"
    media.mkdir(parents=True, exist_ok=True)
    thumb = media / "thumb.webp"
    thumb.write_bytes(b"THUMB-WEBP")
    blob = media / "blob.tgs"
    blob.write_bytes(b"TGS-BLOB")

    custom_emojis.ensure_job("100")
    custom_emojis.mark_ready("100", str(blob), str(thumb), "image/webp")
    custom_emojis.ensure_job("101")
    custom_emojis.mark_ready("101", str(blob), None, "application/x-tgsticker")
    custom_emojis.ensure_job("102")

    client = _client()

    resp = client.get("/api/custom-emoji/100")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/webp")
    assert resp.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.content == b"THUMB-WEBP"

    resp = client.get("/api/custom-emoji/101")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/x-tgsticker")
    assert resp.content == b"TGS-BLOB"

    assert client.get("/api/custom-emoji/102").status_code == 404
    assert client.get("/api/custom-emoji/missing").status_code == 404
