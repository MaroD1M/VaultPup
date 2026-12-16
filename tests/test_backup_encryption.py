"""R10 加密备份、预检、进度与失败告警测试。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.config import get_settings
from vaultpup.export import backup as backup_mod
from vaultpup.export import backup_crypto
from vaultpup.runtime import _prune_backups, backup_tick
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.maintenance import exit_maintenance
from vaultpup.web.system_routes import router


@pytest.fixture(autouse=True)
def _reset_maintenance() -> None:
    exit_maintenance()
    yield
    exit_maintenance()


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_crypto_streaming_roundtrip_and_header(tmp_path):
    payload = os.urandom(2 * 1024 * 1024 + 321)
    source = tmp_path / "source.tar.gz"
    encrypted = tmp_path / "source.tar.gz.enc"
    restored = tmp_path / "restored.tar.gz"
    source.write_bytes(payload)

    backup_crypto.encrypt_archive(source, encrypted, "correct horse", chunk_size=64 * 1024)

    raw = encrypted.read_bytes()
    assert raw.startswith(backup_crypto.MAGIC)
    assert payload[:64] not in raw

    backup_crypto.decrypt_archive(encrypted, restored, "correct horse")
    assert restored.read_bytes() == payload


def test_crypto_wrong_password_and_corruption_are_clear(tmp_path):
    source = tmp_path / "source.tar.gz"
    encrypted = tmp_path / "source.tar.gz.enc"
    source.write_bytes(b"payload" * 1000)
    backup_crypto.encrypt_archive(source, encrypted, "right-password")

    with pytest.raises(backup_crypto.BackupCryptoError, match="密码"):
        backup_crypto.decrypt_archive(encrypted, tmp_path / "wrong.tar.gz", "wrong-password")

    truncated = tmp_path / "truncated.enc"
    truncated.write_bytes(encrypted.read_bytes()[:-8])
    with pytest.raises(backup_crypto.BackupCryptoError, match="损坏"):
        backup_crypto.decrypt_archive(truncated, tmp_path / "bad.tar.gz", "right-password")


def test_encrypted_backup_create_verify_restore_and_legacy_plain(tmp_path):
    archive = backup_mod.create_backup(tmp_path / "secret.tar.gz", passphrase="s3cret")
    assert archive.name == "secret.tar.gz.enc"
    assert backup_crypto.is_encrypted_archive(archive)

    info = backup_mod.verify_backup(archive, passphrase="s3cret")
    assert info["encrypted"] is True
    assert info["integrity"] == "ok"

    with pytest.raises(backup_mod.BackupError, match="需要密码"):
        backup_mod.verify_backup(archive)
    with pytest.raises(backup_mod.BackupError, match="密码"):
        backup_mod.verify_backup(archive, passphrase="wrong")

    target = tmp_path / "restored"
    backup_mod.restore_backup(archive, target=target, passphrase="s3cret")
    assert (target / "manifest.json").is_file()
    assert (target / "db" / "vaultpup.db").is_file()

    plain = backup_mod.create_backup(tmp_path / "legacy.tar.gz")
    assert plain.name == "legacy.tar.gz"
    plain_info = backup_mod.verify_backup(plain)
    assert plain_info["encrypted"] is False
    assert plain_info["integrity"] == "ok"


def test_preflight_reports_encryption_conflicts_disk_and_blockers(tmp_path):
    archive = backup_mod.create_backup(tmp_path / "secret.tar.gz", passphrase="pw")
    settings = get_settings()
    (settings.data_dir / "manifest.json").write_text("live", encoding="utf-8")

    missing = backup_mod.preflight_restore(archive)
    assert missing["encrypted"] is True
    assert missing["verify_ok"] is False
    assert "密码" in (missing["verify_error"] or "")
    assert missing["can_restore"] is False

    result = backup_mod.preflight_restore(archive, passphrase="pw")
    assert result["verify_ok"] is True
    assert result["can_restore"] is True
    assert result["conflict_count"] >= 1
    assert str(settings.data_dir / "manifest.json") in result["conflicts"]
    assert result["disk_free"] is not None


def test_restore_api_progress_and_failure_state(client, monkeypatch, tmp_path):
    backups = get_settings().data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    archive = backup_mod.create_backup(backups / "secret.tar.gz", passphrase="pw")
    stages: list[str] = []

    async def fake_stop() -> None:
        return None

    async def fake_start() -> None:
        return None

    class FakeManager:
        async def stop(self) -> None:
            return None

        async def start(self) -> None:
            return None

    def fake_restore(path, *, passphrase=None, progress=None):
        assert passphrase == "pw"
        assert progress is not None
        for stage in ("verify", "staging", "restore"):
            stages.append(stage)
            progress(stage)
        return {
            "archive": str(path),
            "target": str(get_settings().data_dir),
            "db": str(get_settings().resolved_db_path),
            "media_restored": True,
            "key_restored": False,
            "safety_backup": str(tmp_path / "safety.tar.gz.enc"),
            "safety_backup_name": "safety.tar.gz.enc",
            "integrity": "ok",
            "encrypted": True,
            "requires_restart": True,
        }

    monkeypatch.setattr(backup_mod, "hot_restore_blockers", lambda: [])
    monkeypatch.setattr(backup_mod, "restore_backup_in_place", fake_restore)
    monkeypatch.setattr("vaultpup.runtime.stop_background", fake_stop)
    monkeypatch.setattr("vaultpup.runtime.start_background", fake_start)
    monkeypatch.setattr("vaultpup.settings.botapi_manager.get_manager", lambda: FakeManager())

    response = client.post("/api/backup/restore", json={"name": archive.name, "passphrase": "pw"})
    assert response.status_code == 200
    assert stages == ["verify", "staging", "restore"]
    status = client.get("/api/backup/restore/status").json()
    assert status["state"] == "done"
    assert status["name"] == archive.name


def test_restore_api_failure_sets_error_state(client, monkeypatch, tmp_path):
    backups = get_settings().data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    archive = backup_mod.create_backup(backups / "secret.tar.gz", passphrase="pw")

    async def fake_stop() -> None:
        return None

    async def fake_start() -> None:
        return None

    class FakeManager:
        async def stop(self) -> None:
            return None

        async def start(self) -> None:
            return None

    def broken_restore(path, *, passphrase=None, progress=None):
        raise backup_mod.BackupError("restore exploded")

    monkeypatch.setattr(backup_mod, "hot_restore_blockers", lambda: [])
    monkeypatch.setattr(backup_mod, "restore_backup_in_place", broken_restore)
    monkeypatch.setattr("vaultpup.runtime.stop_background", fake_stop)
    monkeypatch.setattr("vaultpup.runtime.start_background", fake_start)
    monkeypatch.setattr("vaultpup.settings.botapi_manager.get_manager", lambda: FakeManager())

    response = client.post("/api/backup/restore", json={"name": archive.name, "passphrase": "pw"})
    assert response.status_code == 400
    status = client.get("/api/backup/restore/status").json()
    assert status["state"] == "error"
    assert "restore exploded" in status["error"]


async def test_backup_tick_records_and_clears_last_error():
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "1")
    now = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    last = (now - timedelta(hours=3)).isoformat()
    svc.set_state("last_backup_at", last)

    def broken_create():
        raise RuntimeError("boom")

    result = await backup_tick(now=lambda: now, create=broken_create)
    assert result is None
    assert svc.get_state("last_backup_error") == "boom"
    assert svc.get_state("last_backup_at") == last


async def test_backup_tick_success_clears_error_and_uses_secret(monkeypatch, tmp_path):
    svc = get_settings_service()
    svc.set_plain("backup_interval_hours", "1")
    svc.set_state("last_backup_error", "old failure")
    svc.set_secret("backup_passphrase", "auto-pass")
    now = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    calls: list[str | None] = []

    created = tmp_path / "auto.tar.gz.enc"
    created.write_bytes(b"x")

    def fake_create(*, passphrase=None):
        calls.append(passphrase)
        return created

    monkeypatch.setattr("vaultpup.export.backup.create_backup", fake_create)

    result = await backup_tick(now=lambda: now)

    assert result == created
    assert calls == ["auto-pass"]
    assert svc.get_state("last_backup_error") == ""
    assert svc.get_state("last_backup_at") == now.isoformat()


def test_prune_backups_covers_encrypted_archives(tmp_path):
    base = datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()
    names = ["a.tar.gz", "b.tar.gz.enc", "c.tar.gz", "d.tar.gz.enc"]
    for index, name in enumerate(names):
        path = tmp_path / name
        path.write_bytes(b"x")
        os.utime(path, (base + index, base + index))

    removed = _prune_backups(tmp_path, keep=2)

    assert len(removed) == 2
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == [
        "c.tar.gz",
        "d.tar.gz.enc",
    ]


def test_backups_api_lists_encrypted_and_reports_last_error(client):
    directory = get_settings().data_dir / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    plain = directory / "plain.tar.gz"
    encrypted = directory / "secret.tar.gz.enc"
    plain.write_bytes(b"plain")
    encrypted.write_bytes(b"enc")
    os.utime(plain, (100, 100))
    os.utime(encrypted, (200, 200))

    svc = get_settings_service()
    svc.set_state("last_backup_at", "2025-01-01T00:00:00+00:00")
    svc.set_state("last_backup_error", "disk full")

    body = client.get("/api/backups").json()

    assert [item["name"] for item in body["items"]] == ["secret.tar.gz.enc", "plain.tar.gz"]
    assert body["items"][0]["encrypted"] is True
    assert body["items"][1]["encrypted"] is False
    assert body["last_backup_at"] == "2025-01-01T00:00:00+00:00"
    assert body["last_backup_error"] == "disk full"


def test_restore_status_reachable_during_maintenance(monkeypatch):
    from vaultpup.web.maintenance import MaintenanceMiddleware, enter_maintenance

    app = FastAPI()
    app.add_middleware(MaintenanceMiddleware)
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    local = TestClient(app)

    enter_maintenance()
    assert local.get("/api/backup/restore/status").status_code == 200
    assert local.get("/api/backups").status_code == 503
    assert local.get("/healthz").status_code == 200
