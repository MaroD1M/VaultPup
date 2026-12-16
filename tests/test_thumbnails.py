"""Telegram 缩略图优先：归一化映射、迁移补列、worker 回退。"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from sqlalchemy import create_engine, inspect

from vaultpup.config import get_settings
from vaultpup.db import migrate, repository
from vaultpup.dto import MediaRef, MessageData
from vaultpup.ingest import bot_ingest
from vaultpup.ingest.normalize import from_aiogram
from vaultpup.sync import worker


def _message(**overrides):
    base = dict(
        chat=SimpleNamespace(id=1, username=None),
        message_id=1,
        from_user=None,
        date=None,
        text=None,
        caption=None,
        forward_origin=None,
        has_media_spoiler=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _thumb(file_id: str = "thumb-1"):
    return SimpleNamespace(file_id=file_id, file_unique_id="tu", width=320, height=180)


def _png(path: Path, size: tuple[int, int] = (640, 360)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (30, 60, 90)).save(path)


# ---------------------------------------------------------------- normalize


def test_normalize_video_maps_thumbnail_and_keeps_file_id():
    video = SimpleNamespace(
        file_id="video-1", file_unique_id="vu", width=1920, height=1080,
        duration=12, mime_type="video/mp4", file_name="a.mp4", file_size=999,
        thumbnail=_thumb("thumb-video"),
    )
    data = from_aiogram(_message(video=video), account_id=1)

    ref = data.media[0]
    assert ref.kind == "video"
    assert ref.file_id == "video-1"
    assert ref.thumb_file_id == "thumb-video"


def test_normalize_document_maps_thumbnail():
    document = SimpleNamespace(
        file_id="doc-1", file_unique_id="du", file_name="a.pdf",
        mime_type="application/pdf", file_size=123,
        thumbnail=_thumb("thumb-doc"),
    )
    data = from_aiogram(_message(document=document), account_id=1)

    ref = data.media[0]
    assert ref.kind == "document"
    assert ref.file_id == "doc-1"
    assert ref.thumb_file_id == "thumb-doc"


def test_normalize_without_thumbnail_is_none():
    video = SimpleNamespace(
        file_id="video-2", file_unique_id="vu2", width=10, height=10,
        duration=1, mime_type="video/mp4", file_name=None, file_size=1,
    )
    data = from_aiogram(_message(video=video), account_id=1)
    assert data.media[0].thumb_file_id is None


# ----------------------------------------------------------------- migrate


def _table_columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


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


def test_ensure_columns_adds_telegram_thumb_column(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE media ("
            "id INTEGER PRIMARY KEY, kind TEXT NOT NULL, telegram_file_id TEXT)"
        )

    migrate._ensure_columns(engine)

    columns = {col["name"] for col in inspect(engine).get_columns("media")}
    assert "telegram_thumb_file_id" in columns
    engine.dispose()


def test_fresh_alembic_migration_has_telegram_thumb_column(tmp_path, monkeypatch):
    db_path = _reset_db(monkeypatch, tmp_path / "fresh_thumb")
    migrate.upgrade()

    assert "telegram_thumb_file_id" in _table_columns(db_path, "media")
    with sqlite3.connect(db_path) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert version == head


# ------------------------------------------------------------------ worker


class _FakeBot:
    def __init__(self, file_path: str | None = None, *, fail: bool = False):
        self.file_path = file_path
        self.fail = fail
        self.downloaded: list[str] = []

    async def get_file(self, file_id: str):
        if self.fail:
            raise RuntimeError("telegram get_file failed")
        return SimpleNamespace(file_path=self.file_path)

    async def download_file(self, file_path: str, *, destination: Path):
        self.downloaded.append(file_path)
        Path(destination).write_bytes(Path(file_path).read_bytes())


def _patch_bot(monkeypatch, bot) -> None:
    async def fake_get_bot():
        return bot

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)


def _create_media(kind: str = "video", thumb: str | None = None) -> int:
    account = repository.ensure_account("bot", 0)
    data = MessageData(
        account_id=account,
        source="forward",
        tg_chat_id=1,
        tg_message_id=1,
        content_type=kind,  # type: ignore[arg-type]
        media=[
            MediaRef(
                kind=kind,
                file_id="f1",
                file_unique_id="u1",
                thumb_file_id=thumb,
            )
        ],
    )
    msg_id = repository.upsert_message(data)
    return repository.media_for_message(msg_id)[0].id


def test_worker_prefers_telegram_thumbnail(tmp_path, monkeypatch):
    thumb_src = tmp_path / "telegram-thumb.png"
    _png(thumb_src, (800, 400))
    _patch_bot(monkeypatch, _FakeBot(str(thumb_src)))

    blob_src = tmp_path / "blob.png"
    _png(blob_src)

    async def fake_fetch(payload, media, tmp_dir):
        return blob_src, blob_src.stat().st_size

    called = {"local": False}

    def fake_make_thumb(*args, **kwargs):
        called["local"] = True
        return None

    monkeypatch.setattr(worker, "_fetch", fake_fetch)
    monkeypatch.setattr(worker, "_make_thumb", fake_make_thumb)

    media_id = _create_media("video", thumb="thumb-1")
    asyncio.run(worker._handle("download", {"media_id": media_id, "source": "bot"}))

    ready = repository.get_media(media_id)
    assert ready is not None and ready.status == "ready"
    assert ready.thumb_path and Path(ready.thumb_path).is_file()
    assert Path(ready.thumb_path).name == f"{media_id}.webp"
    assert called["local"] is False


def test_telegram_thumb_downloads_when_not_local(tmp_path, monkeypatch):
    thumb_src = tmp_path / "remote-thumb.png"
    _png(thumb_src, (300, 200))
    bot = _FakeBot(str(thumb_src))
    _patch_bot(monkeypatch, bot)

    media = SimpleNamespace(id=7, telegram_thumb_file_id="thumb-7")
    settings = get_settings()
    tmp_dir = settings.media_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    out = asyncio.run(worker._telegram_thumb(media, tmp_dir, settings))

    assert out is not None and out.is_file()
    assert Path(out).name == "7.webp"
    with Image.open(out) as im:
        assert max(im.size) <= settings.thumb_max_px


def test_worker_falls_back_when_telegram_thumb_fails(tmp_path, monkeypatch):
    _patch_bot(monkeypatch, _FakeBot(fail=True))

    blob_src = tmp_path / "blob2.png"
    _png(blob_src)

    async def fake_fetch(payload, media, tmp_dir):
        return blob_src, blob_src.stat().st_size

    fallback = tmp_path / "fallback.webp"
    _png(fallback)
    called = {"local": False}

    def fake_make_thumb(*args, **kwargs):
        called["local"] = True
        return fallback

    monkeypatch.setattr(worker, "_fetch", fake_fetch)
    monkeypatch.setattr(worker, "_make_thumb", fake_make_thumb)

    media_id = _create_media("document", thumb="broken-thumb")
    asyncio.run(worker._handle("download", {"media_id": media_id, "source": "bot"}))

    ready = repository.get_media(media_id)
    assert ready is not None and ready.status == "ready"
    assert ready.thumb_path == str(fallback)
    assert called["local"] is True


def test_pdf_thumb_renders_first_page(tmp_path):
    from vaultpup.media import thumbs

    src = tmp_path / "sample.pdf"
    Image.new("RGB", (600, 900), (240, 240, 240)).save(src, "PDF")
    out = thumbs.pdf_thumb(src, tmp_path / "pdf.webp", max_px=200)

    assert out.is_file()
    with Image.open(out) as image:
        assert image.format == "WEBP"
        assert max(image.size) <= 200


def test_worker_pdf_document_uses_pdf_thumbnail(tmp_path):
    src = tmp_path / "doc.pdf"
    Image.new("RGB", (800, 1200), (255, 255, 255)).save(src, "PDF")

    out = worker._make_thumb(
        src,
        77,
        "document",
        None,
        "application/pdf",
        180,
        0,
        "webp",
        tmp_path,
    )

    assert out is not None and out.is_file()
    with Image.open(out) as image:
        assert image.format == "WEBP"


def test_telegram_thumb_helper_never_raises(monkeypatch):
    _patch_bot(monkeypatch, _FakeBot(fail=True))
    media = SimpleNamespace(id=9, telegram_thumb_file_id="missing")
    settings = get_settings()

    assert asyncio.run(
        worker._telegram_thumb(media, settings.media_dir / "tmp", settings)
    ) is None


def test_telegram_thumb_skips_when_bot_unavailable(monkeypatch):
    async def no_bot():
        return None

    monkeypatch.setattr(bot_ingest, "get_bot", no_bot)
    media = SimpleNamespace(id=10, telegram_thumb_file_id="thumb")
    settings = get_settings()

    assert asyncio.run(
        worker._telegram_thumb(media, settings.media_dir / "tmp", settings)
    ) is None


def test_worker_skips_telegram_thumb_for_local_source(tmp_path, monkeypatch):
    calls: list[str] = []

    async def fake_get_bot():
        calls.append("bot")
        return _FakeBot(str(tmp_path / "unused.png"))

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)

    blob_src = tmp_path / "blob3.png"
    _png(blob_src)

    async def fake_fetch(payload, media, tmp_dir):
        return blob_src, blob_src.stat().st_size

    fallback = tmp_path / "local.webp"
    _png(fallback)
    monkeypatch.setattr(worker, "_fetch", fake_fetch)
    monkeypatch.setattr(worker, "_make_thumb", lambda *a, **k: fallback)

    media_id = _create_media("video", thumb="should-be-ignored")
    asyncio.run(worker._handle("download", {"media_id": media_id, "source": "local"}))

    ready = repository.get_media(media_id)
    assert ready is not None and ready.status == "ready"
    assert ready.thumb_path == str(fallback)
    assert calls == []

