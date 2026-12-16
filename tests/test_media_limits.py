"""媒体并发上限、磁盘配额、临时文件清理与 HEIC 回退。"""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
import time
from pathlib import Path

import pytest

from vaultpup.config import get_settings
from vaultpup.db import repository
from vaultpup.dto import MediaRef, MessageData
from vaultpup.media import thumbs
from vaultpup.settings.service import get_settings_service
from vaultpup.sync import queue, worker


def _create_media(*, kind: str = "photo", size: int | None = None, tg_message_id: int = 1) -> int:
    account = repository.ensure_account("bot", 0)
    data = MessageData(
        account_id=account,
        source="forward",
        tg_chat_id=1,
        tg_message_id=tg_message_id,
        content_type=kind,  # type: ignore[arg-type]
        media=[
            MediaRef(
                kind=kind,
                file_id="f1",
                file_unique_id=f"u{tg_message_id}",
                size=size,
            )
        ],
    )
    msg_id = repository.upsert_message(data)
    return repository.media_for_message(msg_id)[0].id


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def test_worker_limits_download_and_transcode_concurrency(monkeypatch):
    service = get_settings_service()
    service.set_plain("download_concurrency", "1")
    service.set_plain("transcode_concurrency", "2")

    for i in range(4):
        queue.enqueue("download", {"i": i}, dedup_key=f"d{i}")
        queue.enqueue("transcode", {"i": i}, dedup_key=f"t{i}")

    active = {"download": 0, "transcode": 0}
    peak = {"download": 0, "transcode": 0}

    async def fake_handle(job_type: str, payload: dict) -> None:
        active[job_type] += 1
        peak[job_type] = max(peak[job_type], active[job_type])
        try:
            await asyncio.sleep(0.05)
        finally:
            active[job_type] -= 1

    monkeypatch.setattr(worker, "_handle", fake_handle)

    async def scenario() -> None:
        task = asyncio.create_task(worker.run_worker(poll_interval=0.01))
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 5
            while loop.time() < deadline:
                jobs = queue.list_jobs()
                if len(jobs) == 8 and all(job.status == "done" for job in jobs):
                    break
                await asyncio.sleep(0.01)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    asyncio.run(scenario())

    assert peak["download"] == 1
    assert peak["transcode"] == 2


def test_thumb_generation_respects_transcode_concurrency(tmp_path, monkeypatch):
    service = get_settings_service()
    service.set_plain("download_concurrency", "5")
    service.set_plain("transcode_concurrency", "1")

    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def fake_thumb(src, dest, max_px=512):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(0.05)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"thumb")
            return dest
        finally:
            with lock:
                state["active"] -= 1

    monkeypatch.setattr(thumbs, "image_thumb", fake_thumb)

    jobs = []
    for i in range(1, 4):
        src = tmp_path / f"photo{i}.png"
        src.write_bytes(b"photo" * i)
        media_id = _create_media(kind="photo", tg_message_id=i)
        jobs.append(
            worker._handle(
                "download",
                {"media_id": media_id, "source": "local", "local_path": str(src)},
            )
        )

    async def scenario() -> None:
        await asyncio.gather(*jobs)

    asyncio.run(scenario())

    assert state["peak"] == 1


def test_disk_quota_blocks_when_already_full(tmp_path):
    service = get_settings_service()
    service.set_plain("max_disk_mb", "1")
    settings = get_settings()

    existing = settings.media_dir / "blobs" / "existing.bin"
    _write(existing, 1024 * 1024)
    worker._reset_usage_cache()

    media_id = _create_media(kind="document")
    src = tmp_path / "incoming.bin"
    _write(src, 10)

    with pytest.raises(worker.PermanentMediaError):
        asyncio.run(
            worker._handle(
                "download",
                {"media_id": media_id, "source": "local", "local_path": str(src)},
            )
        )

    media = repository.get_media(media_id)
    assert media is not None
    assert media.status == "failed"
    assert media.error and "磁盘配额已满" in media.error
    # 配额只阻止新下载，不删除已有文件。
    assert existing.exists()
    assert existing.stat().st_size == 1024 * 1024


def test_disk_quota_blocks_when_incoming_would_exceed(tmp_path, monkeypatch):
    service = get_settings_service()
    service.set_plain("max_disk_mb", "1")
    settings = get_settings()

    existing = settings.media_dir / "blobs" / "existing.bin"
    _write(existing, 600 * 1024)
    worker._reset_usage_cache()

    media_id = _create_media(kind="document")
    src = tmp_path / "incoming.bin"
    _write(src, 600 * 1024)

    called = {"fetch": False}

    async def fake_fetch(payload, media, tmp_dir):
        called["fetch"] = True
        raise AssertionError("配额已满时不应开始下载")

    monkeypatch.setattr(worker, "_fetch", fake_fetch)

    with pytest.raises(worker.PermanentMediaError):
        asyncio.run(
            worker._handle(
                "download",
                {"media_id": media_id, "source": "local", "local_path": str(src)},
            )
        )

    media = repository.get_media(media_id)
    assert media is not None
    assert media.status == "failed"
    assert media.error and "磁盘配额已满" in media.error
    assert called["fetch"] is False
    assert existing.exists()


def test_disk_quota_checks_actual_size_after_fetch(tmp_path, monkeypatch):
    service = get_settings_service()
    service.set_plain("max_disk_mb", "1")
    settings = get_settings()

    _write(settings.media_dir / "blobs" / "existing.bin", 700 * 1024)
    worker._reset_usage_cache()

    # size_bytes 缺失：下载前只能检查当前占用，下载后必须再用实际大小拦截。
    media_id = _create_media(kind="document")

    async def fake_fetch(payload, media, tmp_dir):
        tmp_path = tmp_dir / "incoming.bin"
        _write(tmp_path, 500 * 1024)
        return tmp_path, tmp_path.stat().st_size

    monkeypatch.setattr(worker, "_fetch", fake_fetch)

    with pytest.raises(worker.PermanentMediaError):
        asyncio.run(
            worker._handle("download", {"media_id": media_id, "source": "local"})
        )

    media = repository.get_media(media_id)
    assert media is not None
    assert media.status == "failed"
    assert media.error and "磁盘配额已满" in media.error
    assert not (settings.media_dir / "tmp" / "incoming.bin").exists()


def test_cleanup_tmp_removes_only_expired_files(tmp_path):
    settings = get_settings()
    tmp_dir = settings.media_dir / "tmp"
    old = tmp_dir / "old.bin"
    fresh = tmp_dir / "fresh.bin"
    nested = tmp_dir / "nested" / "old.bin"
    _write(old, 4)
    _write(fresh, 4)
    _write(nested, 4)

    now = time.time()
    for path in (old, nested):
        os.utime(path, (now - 3 * 3600, now - 3 * 3600))
    os.utime(fresh, (now, now))

    removed = worker._cleanup_tmp(settings.media_dir, ttl_hours=1, now=now)

    assert removed == 2
    assert not old.exists()
    assert not nested.exists()
    assert fresh.exists()


def test_cleanup_tmp_swallows_filesystem_errors(monkeypatch):
    settings = get_settings()
    tmp_dir = settings.media_dir / "tmp"
    target = tmp_dir / "stuck.bin"
    _write(target, 4)

    def boom(self, *args, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "unlink", boom)

    assert worker._cleanup_tmp(tmp_dir, ttl_hours=0) == 0
    assert target.exists()


def test_heic_thumb_failure_falls_back_without_breaking_download(tmp_path, monkeypatch):
    def unsupported(*args, **kwargs):
        raise RuntimeError("HEIC 解码不可用")

    monkeypatch.setattr(thumbs, "image_thumb", unsupported)

    media_id = _create_media(kind="photo")
    src = tmp_path / "image.heic"
    src.write_bytes(b"not-a-real-heic")

    asyncio.run(
        worker._handle(
            "download",
            {"media_id": media_id, "source": "local", "local_path": str(src)},
        )
    )

    media = repository.get_media(media_id)
    assert media is not None
    assert media.status == "ready"
    assert media.thumb_path is None
