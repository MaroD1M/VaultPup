"""系统设置导出/导入、存储/关于/备份 API 与定时备份测试。"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import vaultpup
from vaultpup.config import get_settings
from vaultpup.export import backup as backup_mod
from vaultpup.runtime import _prune_backups, backup_tick
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.maintenance import (
    MaintenanceMiddleware,
    enter_maintenance,
    exit_maintenance,
    is_maintenance,
)
from vaultpup.web.settings_routes import router as settings_router
from vaultpup.web.system_routes import router


@pytest.fixture(autouse=True)
def _reset_maintenance() -> None:
    exit_maintenance()
    yield
    exit_maintenance()


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(settings_router)
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_export_plain_excludes_secrets_and_includes_media_keys():
    svc = get_settings_service()
    svc.set_secret("bot_token", "secret-token")
    svc.set_secret("api_hash", "secret-hash")
    svc.set_secret("proxy_url", "socks5://user:pass@host:1080")
    svc.set_secret("admin_password_hash", "scrypt$salt$hash")
    svc.set_plain("download_concurrency", "5")
    svc.set_plain("sticker_format", "gif")
    svc.set_plain("backup_interval_hours", "12")

    data = svc.export_plain()

    assert data["download_concurrency"] == 5
    assert data["sticker_format"] == "gif"
    assert data["backup_interval_hours"] == 12
    assert data["backup_keep"] == 7
    assert data["max_disk_mb"] == 0
    assert data["tmp_ttl_hours"] == 24
    assert data["thumb_max_px"] == 512
    for key in ("bot_token", "api_hash", "proxy_url", "admin_password_hash"):
        assert key not in data


def test_mask_all_media_setting_roundtrip_and_validation():
    svc = get_settings_service()
    assert svc.get_mask_all_media() is False
    assert svc.masked_settings()["mask_all_media"] is False
    assert svc.export_plain()["mask_all_media"] is False

    svc.set_mask_all_media(True)
    assert svc.get_mask_all_media() is True
    assert svc.masked_settings()["mask_all_media"] is True
    assert svc.export_plain()["mask_all_media"] is True

    result = svc.import_plain({"mask_all_media": "0"})
    assert result["applied"] == ["mask_all_media"]
    assert svc.get_mask_all_media() is False
    assert svc.import_plain({"mask_all_media": "maybe"})["skipped"] == ["mask_all_media"]
    with pytest.raises(ValueError):
        svc.set_mask_all_media("maybe")


def test_import_plain_validates_types_ranges_and_whitelist():
    svc = get_settings_service()
    result = svc.import_plain(
        {
            "download_concurrency": "4",
            "thumb_max_px": 99999,
            "sticker_format": "png",
            "backup_keep": 0,
            "max_disk_mb": "0",
            "language": "en",
            "notify_admin_on_ingest": "true",
            "bot_token": "should-not-import",
            "unknown_key": 1,
        }
    )

    assert set(result["applied"]) == {
        "download_concurrency",
        "max_disk_mb",
        "language",
        "notify_admin_on_ingest",
    }
    assert {"thumb_max_px", "sticker_format", "backup_keep", "bot_token", "unknown_key"} <= set(
        result["skipped"]
    )
    assert svc.get_int("download_concurrency", 3) == 4
    assert svc.get_int("max_disk_mb", 0) == 0
    assert svc.get_sticker_format() == "webp"
    assert svc.get_int("backup_keep", 7) == 7
    assert svc.get_language() == "en"
    assert svc.get_notify_admin_on_ingest() is True
    assert svc.get_secret("bot_token") is None


def test_settings_export_import_api(client: TestClient):
    svc = get_settings_service()
    svc.set_secret("bot_token", "secret-token")

    exported = client.get("/api/settings/export")
    assert exported.status_code == 200
    body = exported.json()
    assert body["version"] == 1
    assert body["exported_at"]
    assert isinstance(body["settings"], dict)
    assert "bot_token" not in body["settings"]

    response = client.post(
        "/api/settings/import",
        json={
            "version": body["version"],
            "exported_at": body["exported_at"],
            "settings": {"page_size": 33, "language": "en", "backup_keep": "5"},
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload["applied"]) == {"page_size", "language", "backup_keep"}
    assert payload["skipped"] == []
    assert svc.get_int("page_size", 50) == 33
    assert svc.get_language() == "en"
    assert svc.get_int("backup_keep", 7) == 5

    bare = client.post("/api/settings/import", json={"page_size": 44})
    assert bare.status_code == 200
    assert bare.json()["applied"] == ["page_size"]
    assert svc.get_int("page_size", 50) == 44


def test_storage_api_reports_disk_and_media_sizes(client: TestClient):
    settings = get_settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    (settings.media_dir / "blob.bin").write_bytes(b"x" * 10)
    backups = settings.data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    (backups / "vaultpup-old.tar.gz").write_bytes(b"y" * 20)

    body = client.get("/api/storage").json()

    assert body["data_dir"] == str(settings.data_dir)
    assert body["db_bytes"] > 0
    assert body["media_bytes"] == 10
    assert body["media_count"] == 1
    assert body["backups_count"] == 1
    assert body["backups_bytes"] == 20
    assert body["disk"]["total"] > 0
    assert body["disk"]["free"] >= 0
    assert body["quota"]["max_disk_mb"] == 0
    assert body["quota"]["backup_keep"] == 7


def test_about_api_shape(client: TestClient):
    body = client.get("/api/about").json()

    assert body["version"] == vaultpup.__version__
    assert body["license"] == "MIT"
    assert body["python"]
    assert body["sqlite"]
    assert body["db_path"] == str(get_settings().resolved_db_path)
    assert isinstance(body["bot_api_binary"], bool)
    assert "frontend_version" in body


def test_backups_list_sorted_newest_first(client: TestClient):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    older = directory / "vaultpup-old.tar.gz"
    newer = directory / "vaultpup-new.tar.gz"
    older.write_bytes(b"old")
    newer.write_bytes(b"newer")
    base = datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()
    os.utime(older, (base, base))
    os.utime(newer, (base + 60, base + 60))

    items = client.get("/api/backups").json()["items"]

    assert [item["name"] for item in items] == ["vaultpup-new.tar.gz", "vaultpup-old.tar.gz"]
    assert items[0]["size"] == 5
    assert items[0]["mtime"] == int(base + 60)


def test_backup_api_creates_and_reports_size(client: TestClient, monkeypatch, tmp_path):
    target = get_settings().data_dir / "backups" / "vaultpup-fake.tar.gz"

    def fake_create():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"backup-bytes")
        return target

    monkeypatch.setattr(backup_mod, "create_backup", fake_create)

    response = client.post("/api/backup")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["path"] == str(target)
    assert body["name"] == target.name
    assert body["size"] == len(b"backup-bytes")
    svc = get_settings_service()
    assert svc.get_state("last_backup_at")
    assert not svc.get_state("last_backup_error")


def test_backup_api_deletes_backup(client: TestClient):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "vaultpup-delete-me.tar.gz"
    target.write_bytes(b"backup")

    response = client.post("/api/backup/delete", json={"name": target.name})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "name": target.name}
    assert not target.exists()
    assert client.post("/api/backup/delete", json={"name": target.name}).status_code == 404
    assert client.post("/api/backup/delete", json={"name": "../evil.tar.gz"}).status_code == 400


def test_backup_api_failure_returns_500(client: TestClient, monkeypatch):
    def broken_create():
        raise backup_mod.BackupError("disk full")

    monkeypatch.setattr(backup_mod, "create_backup", broken_create)

    response = client.post("/api/backup")

    assert response.status_code == 500
    assert "disk full" in response.json()["detail"]
    assert get_settings_service().get_state("last_backup_error") == "disk full"


async def test_backup_tick_disabled_does_not_create(monkeypatch):
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "0")
    calls: list[int] = []

    result = await backup_tick(create=lambda: calls.append(1))

    assert result is None
    assert calls == []


async def test_backup_tick_due_creates_and_prunes():
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "1")
    svc.set_plain("backup_keep", "2")
    now = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    svc.set_state("last_backup_at", (now - timedelta(hours=2)).isoformat())

    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    base = now.timestamp()
    for index in range(4):
        path = directory / f"vaultpup-old-{index}.tar.gz"
        path.write_bytes(b"old")
        os.utime(path, (base - 100 + index, base - 100 + index))
    created = directory / "vaultpup-new.tar.gz"
    created.write_bytes(b"new")
    os.utime(created, (base, base))
    calls: list[int] = []

    def fake_create():
        calls.append(1)
        return created

    result = await backup_tick(now=lambda: now, create=fake_create)

    assert result == created
    assert calls == [1]
    assert svc.get_state("last_backup_at") == now.isoformat()
    remaining = sorted(path.name for path in directory.glob("*.tar.gz"))
    assert remaining == ["vaultpup-new.tar.gz", "vaultpup-old-3.tar.gz"]


async def test_backup_tick_not_due_skips():
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "24")
    now = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    svc.set_state("last_backup_at", now.isoformat())
    calls: list[int] = []

    result = await backup_tick(
        now=lambda: now + timedelta(hours=1), create=lambda: calls.append(1)
    )

    assert result is None
    assert calls == []


async def test_backup_tick_failure_keeps_last_backup_at():
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "1")
    now = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    last = (now - timedelta(hours=3)).isoformat()
    svc.set_state("last_backup_at", last)

    def broken_create():
        raise RuntimeError("boom")

    result = await backup_tick(now=lambda: now, create=broken_create)

    assert result is None
    assert svc.get_state("last_backup_at") == last


def test_prune_backups_keeps_newest(tmp_path):
    base = datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()
    for index in range(3):
        path = tmp_path / f"vaultpup-{index}.tar.gz"
        path.write_bytes(b"x")
        os.utime(path, (base + index, base + index))

    removed = _prune_backups(tmp_path, keep=1)

    assert len(removed) == 2
    assert [path.name for path in tmp_path.glob("*.tar.gz")] == ["vaultpup-2.tar.gz"]


def test_logs_endpoint_tails_and_redacts(client: TestClient):
    from vaultpup.config import get_settings
    from vaultpup.settings.service import get_settings_service

    directory = get_settings().data_dir / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bot-api.log").write_text(
        "line one\nline two\napi_hash=secret-value\n", encoding="utf-8"
    )
    (directory / "uvicorn.log").write_text(
        "boot line\napi_hash=secret-value\n", encoding="utf-8"
    )
    get_settings_service().set_secret("api_hash", "secret-value")

    response = client.get("/api/logs", params={"source": "bot-api", "lines": 2})
    assert response.status_code == 200
    body = response.json()
    assert "line two" in body["content"]
    assert "secret-value" not in body["content"]

    for source in ("uvicorn", "app"):
        uvicorn = client.get("/api/logs", params={"source": source, "lines": 10})
        assert uvicorn.status_code == 200
        assert "boot line" in uvicorn.json()["content"]
        assert "secret-value" not in uvicorn.json()["content"]

    assert client.get("/api/logs", params={"source": "unknown"}).status_code == 400


def _supervisord_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def test_supervisord_and_entrypoint_configure_log_pipeline():
    root = Path(__file__).resolve().parents[1]
    config = (root / "deploy" / "supervisord.conf").read_text(encoding="utf-8")
    sections = _supervisord_sections(config)

    uvicorn = sections["program:uvicorn"]
    assert "stdout_logfile=/data/logs/uvicorn.log" in uvicorn
    assert "stdout_logfile_maxbytes=" in uvicorn
    assert "redirect_stderr=true" in uvicorn
    assert "stdout_logfile=/dev/stdout" not in uvicorn

    log_tail = sections["program:log-tail"]
    assert "tail -n 50 -F" in log_tail
    for name in ("uvicorn.log", "bot-api.log", "supervisord.log"):
        assert f"/data/logs/{name}" in log_tail
    assert "stdout_logfile=/dev/fd/1" in log_tail
    assert "autorestart=true" in log_tail

    entrypoint = (root / "deploy" / "entrypoint.sh").read_text(encoding="utf-8")
    for name in ("uvicorn.log", "bot-api.log", "supervisord.log"):
        assert name in entrypoint


def test_backup_restore_api_runs_maintenance_and_requires_restart(client: TestClient, monkeypatch):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "vaultpup-restore.tar.gz"
    archive.write_bytes(b"archive")

    events: list[tuple[str, str]] = []

    monkeypatch.setattr(backup_mod, "hot_restore_blockers", lambda: [])

    def fake_restore(path):
        events.append(("restore", path.name))
        return {
            "archive": str(path),
            "target": str(get_settings().data_dir),
            "db": str(get_settings().resolved_db_path),
            "media_restored": True,
            "key_restored": True,
            "safety_backup": str(directory / "vaultpup-pre-restore.tar.gz"),
            "safety_backup_name": "vaultpup-pre-restore.tar.gz",
            "integrity": "ok",
            "requires_restart": True,
        }

    async def fake_stop() -> None:
        events.append(("stop", "background"))

    class FakeManager:
        async def stop(self) -> None:
            events.append(("stop", "bot-api"))

        async def start(self) -> None:
            events.append(("start", "bot-api"))

    monkeypatch.setattr(backup_mod, "restore_backup_in_place", fake_restore)
    monkeypatch.setattr("vaultpup.runtime.stop_background", fake_stop)
    monkeypatch.setattr("vaultpup.settings.botapi_manager.get_manager", lambda: FakeManager())

    response = client.post("/api/backup/restore", json={"name": archive.name})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["maintenance_mode"] is True
    assert body["requires_restart"] is True
    assert body["safety_backup_name"] == "vaultpup-pre-restore.tar.gz"
    assert "重启容器" in body["message"]
    assert ("stop", "background") in events
    assert ("stop", "bot-api") in events
    assert ("restore", archive.name) in events
    assert ("start", "bot-api") not in events
    assert is_maintenance() is True


def test_backup_restore_api_refuses_unsafe_hot_restore(client: TestClient, monkeypatch):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "vaultpup-restore.tar.gz"
    archive.write_bytes(b"archive")
    called: list[str] = []

    monkeypatch.setattr(backup_mod, "hot_restore_blockers", lambda: ["多进程模式"])
    monkeypatch.setattr(
        backup_mod,
        "restore_backup_in_place",
        lambda path: called.append(str(path)),
    )

    response = client.post("/api/backup/restore", json={"name": archive.name})

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "无法安全热恢复" in detail
    assert "CLI" in detail
    assert called == []


def test_backup_restore_api_failure_resumes_background(client: TestClient, monkeypatch):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "vaultpup-restore.tar.gz"
    archive.write_bytes(b"archive")
    events: list[str] = []

    def broken_restore(path):
        raise backup_mod.BackupError("boom")

    async def fake_stop() -> None:
        events.append("stop")

    async def fake_start() -> None:
        events.append("start-background")

    class FakeManager:
        async def stop(self) -> None:
            events.append("stop-bot-api")

        async def start(self) -> None:
            events.append("start-bot-api")

    monkeypatch.setattr(backup_mod, "hot_restore_blockers", lambda: [])
    monkeypatch.setattr(backup_mod, "restore_backup_in_place", broken_restore)
    monkeypatch.setattr("vaultpup.runtime.stop_background", fake_stop)
    monkeypatch.setattr("vaultpup.runtime.start_background", fake_start)
    monkeypatch.setattr("vaultpup.settings.botapi_manager.get_manager", lambda: FakeManager())

    response = client.post("/api/backup/restore", json={"name": archive.name})

    assert response.status_code == 400
    assert "boom" in response.json()["detail"]
    assert events == ["stop", "stop-bot-api", "start-bot-api", "start-background"]
    assert is_maintenance() is False


def test_maintenance_middleware_blocks_business_but_health_stays_up():
    app = FastAPI()
    app.add_middleware(MaintenanceMiddleware)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/messages")
    def messages() -> dict[str, list]:
        return {"items": []}

    @app.get("/")
    def index() -> str:
        return "ok"

    test_client = TestClient(app)
    enter_maintenance()
    try:
        health_response = test_client.get("/healthz")
        api_response = test_client.get("/api/messages")
        page_response = test_client.get("/")
    finally:
        exit_maintenance()

    assert health_response.status_code == 200
    assert health_response.json()["status"] == "maintenance"
    assert api_response.status_code == 503
    assert api_response.json()["maintenance"] is True
    assert page_response.status_code == 503
    assert "恢复备份" in page_response.text
    assert test_client.get("/api/messages").status_code == 200


def test_media_retry_endpoint_requeues_and_rejects_active():
    from vaultpup.db import repository
    from vaultpup.dto import MediaRef, MessageData
    from vaultpup.sync import queue
    from vaultpup.web.media_routes import router as media_router

    account = repository.ensure_account("bot", 0)
    msg_id = repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=901,
            content_type="photo",
            media=[
                MediaRef(
                    kind="photo",
                    file_id="f-retry",
                    file_unique_id="u-retry",
                )
            ],
        )
    )
    media = repository.media_for_message(msg_id)[0]
    repository.mark_media_failed(media.id, "boom")

    app = FastAPI()
    app.include_router(media_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    response = client.post(f"/api/media/{media.id}/retry")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["status"] == "pending"
    assert repository.get_media(media.id).status == "pending"

    jobs = [j for j in queue.list_jobs() if j.type == "download"]
    assert len(jobs) == 1
    assert jobs[0].status == "pending"
    assert jobs[0].dedup_key == f"download:{media.id}"

    status = client.get(f"/api/media/{media.id}/status")
    assert status.status_code == 200
    assert status.json()["status"] == "pending"

    again = client.post(f"/api/media/{media.id}/retry")
    assert again.status_code == 409


def _seed_storage_records() -> dict[str, Path]:
    from vaultpup.db.models import Account, Chat, Media, Message
    from vaultpup.db.session import session_scope

    settings = get_settings()
    blobs = settings.media_dir / "blobs"
    thumbs = settings.media_dir / "thumbs"
    blobs.mkdir(parents=True, exist_ok=True)
    thumbs.mkdir(parents=True, exist_ok=True)

    blob_a = blobs / ("a" * 64)
    blob_b = blobs / ("b" * 64)
    orphan = blobs / ("c" * 64)
    thumb = thumbs / "1.webp"
    orphan_thumb = thumbs / "2.webp"
    blob_a.write_bytes(b"a" * 100)
    blob_b.write_bytes(b"b" * 200)
    orphan.write_bytes(b"c" * 7)
    thumb.write_bytes(b"t" * 5)
    orphan_thumb.write_bytes(b"u" * 3)

    with session_scope() as db:
        account = Account(
            kind="bot", telegram_id=99, username="tester", display_name="Tester"
        )
        db.add(account)
        db.flush()
        db.add(
            Chat(
                account_id=account.id,
                tg_chat_id=-100500,
                type="channel",
                title="Archive",
            )
        )
        message = Message(
            account_id=account.id,
            tg_chat_id=-100500,
            tg_message_id=1,
            source="forward",
            content_type="photo",
        )
        db.add(message)
        db.flush()
        db.add_all(
            [
                Media(
                    message_id=message.id,
                    kind="photo",
                    telegram_file_unique_id="u-dup",
                    sha256="a" * 64,
                    size_bytes=100,
                    blob_path=str(blob_a),
                    thumb_path=str(thumb),
                    status="ready",
                ),
                Media(
                    message_id=message.id,
                    kind="photo",
                    telegram_file_unique_id="u-dup",
                    sha256="a" * 64,
                    size_bytes=100,
                    blob_path=str(blob_a),
                    status="ready",
                ),
                Media(
                    message_id=message.id,
                    kind="photo",
                    telegram_file_unique_id="u-unique",
                    sha256="b" * 64,
                    size_bytes=200,
                    blob_path=str(blob_b),
                    status="ready",
                ),
            ]
        )

    return {
        "blob_a": blob_a,
        "blob_b": blob_b,
        "orphan": orphan,
        "thumb": thumb,
        "orphan_thumb": orphan_thumb,
    }


def test_storage_api_includes_source_usage(client: TestClient):
    _seed_storage_records()

    body = client.get("/api/storage").json()

    assert len(body["sources"]) == 1
    source = body["sources"][0]
    assert source["title"] == "Archive"
    assert source["tg_chat_id"] == -100500
    assert source["message_count"] == 1
    assert source["media_count"] == 3
    assert source["media_bytes"] == 400


def test_storage_report_finds_duplicates_and_orphans(client: TestClient):
    paths = _seed_storage_records()

    body = client.get("/api/storage/report", params={"limit": 10}).json()

    assert body["duplicate_group_count"] == 2
    assert body["duplicate_item_count"] == 4
    assert body["duplicate_reclaimable_bytes"] == 200
    groups = {group["type"]: group for group in body["duplicates"]}
    assert groups["sha256"]["key"] == "a" * 64
    assert groups["sha256"]["count"] == 2
    assert groups["sha256"]["reclaimable_bytes"] == 100
    assert groups["unique_id"]["key"] == "u-dup"
    assert groups["unique_id"]["count"] == 2
    assert groups["unique_id"]["reclaimable_bytes"] == 100

    assert body["orphan_blobs"]["total"] == 3
    assert body["orphan_blobs"]["referenced"] == 2
    assert body["orphan_blobs"]["orphan"] == 1
    assert body["orphan_blobs"]["orphan_bytes"] == 7
    assert body["orphan_blobs"]["items"] == [{"name": "c" * 64, "size": 7}]
    assert body["orphan_thumbs"]["total"] == 2
    assert body["orphan_thumbs"]["referenced"] == 1
    assert body["orphan_thumbs"]["orphan"] == 1
    assert body["orphan_thumbs"]["orphan_bytes"] == 3
    assert paths["orphan"].exists()
    assert paths["orphan_thumb"].exists()
    assert client.get("/api/storage/report", params={"limit": 0}).json()["limit"] == 1


def test_storage_gc_dry_run_then_explicit_cleanup(client: TestClient):
    paths = _seed_storage_records()

    dry = client.post("/api/storage/gc", json={})
    assert dry.status_code == 200
    dry_body = dry.json()
    assert dry_body["dry_run"] is True
    assert dry_body["targets"] == [
        "orphans",
        "thumbs",
        "local",
        "stickers",
        "avatars",
        "custom_emojis",
    ]
    assert dry_body["scanned"] == 5
    assert dry_body["deleted"] == 0
    assert dry_body["freed_bytes"] == 0
    assert dry_body["orphans"]["orphan"] == 1
    assert dry_body["thumbs"]["orphan"] == 1
    assert paths["orphan"].exists()
    assert paths["orphan_thumb"].exists()

    unsafe = client.post(
        "/api/storage/gc", json={"dry_run": False, "targets": ["orphans", "thumbs"]}
    )
    assert unsafe.status_code == 400
    assert "DELETE" in unsafe.json()["detail"]
    assert paths["orphan"].exists()
    assert paths["orphan_thumb"].exists()

    bad_target = client.post("/api/storage/gc", json={"targets": ["cache"]})
    assert bad_target.status_code == 400
    bad_dry = client.post("/api/storage/gc", json={"dry_run": "yes"})
    assert bad_dry.status_code == 400

    old = time.time() - 3600
    for raw in (paths["orphan"], paths["orphan_thumb"]):
        os.utime(raw, (old, old))

    applied = client.post(
        "/api/storage/gc",
        json={"dry_run": False, "targets": ["orphans", "thumbs"], "confirm": "DELETE"},
    )
    assert applied.status_code == 200
    body = applied.json()
    assert body["dry_run"] is False
    assert body["deleted"] == 2
    assert body["freed_bytes"] == 10
    assert not paths["orphan"].exists()
    assert not paths["orphan_thumb"].exists()
    assert paths["blob_a"].exists()
    assert paths["blob_b"].exists()
    assert paths["thumb"].exists()


def test_spa_static_route_blocks_path_traversal(tmp_path, monkeypatch):
    from vaultpup.web import routes as routes_mod

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("spa-index", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("top-secret", encoding="utf-8")
    monkeypatch.setattr(routes_mod, "_FRONTEND_DIST", dist)

    asset = routes_mod.spa("assets/app.js")
    assert Path(asset.path).name == "app.js"

    for value in ("../secret.txt", "..%2fsecret.txt", "/etc/passwd", "../../../../etc/passwd"):
        response = routes_mod.spa(value)
        assert getattr(response, "path", None) != secret
        if hasattr(response, "path"):
            assert Path(response.path).name == "index.html"
        else:
            assert response.body == b"spa-index"


def test_log_redaction_scrubs_nested_sensitive_values():
    from vaultpup.logging import _redact

    event = {
        "event": "test",
        "bot_token": "secret-token",
        "nested": {"password": "pw", "ok": "visible", "items": [{"api_hash": "h"}]},
    }
    redacted = _redact(None, "info", event)
    assert redacted["bot_token"] == "***"
    assert redacted["nested"]["password"] == "***"
    assert redacted["nested"]["items"][0]["api_hash"] == "***"
    assert redacted["nested"]["ok"] == "visible"


def test_storage_gc_skips_recent_orphans(client: TestClient):
    paths = _seed_storage_records()
    response = client.post(
        "/api/storage/gc",
        json={"dry_run": False, "targets": ["orphans"], "confirm": "DELETE"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["deleted"] == 0
    assert body["orphans"]["skipped_recent"] == 1
    assert paths["orphan"].exists()
