"""系统 API：存储用量、关于、备份与设置导出/导入。"""

from __future__ import annotations

import asyncio
import inspect
import os
import platform
import shutil
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from vaultpup import __version__
from vaultpup.config import get_settings
from vaultpup.logging import get_logger
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user

log = get_logger(__name__)

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])

EXPORT_VERSION = 1

_restore_lock = asyncio.Lock()
_progress_lock = threading.Lock()
_restore_progress: dict[str, Any] = {
    "state": "idle",
    "name": None,
    "error": None,
    "started_at": None,
    "updated_at": None,
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _progress_reset(name: str) -> None:
    now = _iso_now()
    with _progress_lock:
        _restore_progress.update(
            state="stop",
            name=name,
            error=None,
            started_at=now,
            updated_at=now,
        )


def _progress_stage(stage: str) -> None:
    with _progress_lock:
        _restore_progress["state"] = stage
        _restore_progress["updated_at"] = _iso_now()


def _progress_finish(state: str, error: str | None = None) -> None:
    with _progress_lock:
        _restore_progress["state"] = state
        if error is not None:
            _restore_progress["error"] = error
        _restore_progress["updated_at"] = _iso_now()


def _progress_snapshot() -> dict[str, Any]:
    with _progress_lock:
        return dict(_restore_progress)


def _invoke_restore(
    func: Any,
    path: Path,
    *,
    passphrase: str | None,
    progress: Any,
) -> dict[str, Any]:
    params: Any
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        params = {}
    kwargs: dict[str, Any] = {}
    if "passphrase" in params:
        kwargs["passphrase"] = passphrase
    if "progress" in params:
        kwargs["progress"] = progress
    return func(path, **kwargs)


def _dir_stats(path: Path) -> tuple[int, int]:
    total = 0
    count = 0
    if not path.is_dir():
        return total, count
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def _db_bytes(db_path: Path) -> int:
    total = 0
    for candidate in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        try:
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            continue
    return total


def _backup_dir() -> Path:
    return get_settings().data_dir / "backups"


def _is_backup_name(name: str) -> bool:
    return name.endswith(".tar.gz") or name.endswith(".tar.gz.enc")


def _backup_items() -> list[dict[str, Any]]:
    directory = _backup_dir()
    if not directory.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in directory.iterdir():
        if not path.is_file() or not _is_backup_name(path.name):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
                "mtime_iso": datetime.fromtimestamp(
                    stat.st_mtime, tz=timezone.utc
                ).isoformat(),
                "path": str(path),
                "encrypted": path.name.endswith(".tar.gz.enc"),
            }
        )
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items


def _resolve_backup_name(name: str) -> Path:
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or not _is_backup_name(name):
        raise HTTPException(status_code=400, detail="备份名称非法")
    directory = _backup_dir().resolve()
    path = (directory / name).resolve()
    if path.parent != directory:
        raise HTTPException(status_code=400, detail="备份名称非法")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="备份不存在")
    return path


def _passphrase_from(body: dict[str, Any], key: str = "passphrase") -> str | None:
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="密码必须为字符串")
    if len(value) > 4096:
        raise HTTPException(status_code=400, detail="密码过长")
    return value


def _dispose_engine() -> None:
    try:
        from vaultpup.db.session import get_engine

        get_engine().dispose()
    except Exception as exc:  # noqa: BLE001 - 释放连接失败不应掩盖恢复结果
        log.warning("restore_engine_dispose_failed", error=str(exc))


async def _stop_for_restore() -> None:
    from vaultpup.runtime import stop_background
    from vaultpup.settings.botapi_manager import get_manager

    await stop_background()
    try:
        await get_manager().stop()
    except Exception as exc:  # noqa: BLE001 - 继续恢复，但记录 bot-api 停止失败
        log.warning("restore_bot_api_stop_failed", error=str(exc))
    _dispose_engine()


async def _resume_after_failed_restore() -> None:
    from vaultpup.runtime import start_background
    from vaultpup.settings.botapi_manager import get_manager

    try:
        await get_manager().start()
    except Exception as exc:  # noqa: BLE001
        log.warning("restore_bot_api_resume_failed", error=str(exc))
    try:
        await start_background()
    except Exception as exc:  # noqa: BLE001
        log.warning("restore_background_resume_failed", error=str(exc))


def _disk_usage(path: Path) -> dict[str, int] | None:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return {"total": usage.total, "free": usage.free, "used": usage.used}


def _source_usage(limit: int) -> list[dict[str, Any]]:
    from sqlalchemy import and_, func, select

    from vaultpup.db.models import Chat, Media, Message
    from vaultpup.db.session import session_scope

    media_bytes = func.coalesce(func.sum(Media.size_bytes), 0)
    stmt = (
        select(
            Message.tg_chat_id,
            func.max(Chat.title).label("title"),
            func.count(func.distinct(Message.id)).label("message_count"),
            func.count(Media.id).label("media_count"),
            media_bytes.label("media_bytes"),
        )
        .select_from(Media)
        .join(Message, Media.message_id == Message.id)
        .outerjoin(
            Chat,
            and_(
                Chat.account_id == Message.account_id,
                Chat.tg_chat_id == Message.tg_chat_id,
            ),
        )
        .where(Message.is_deleted.is_(False))
        .group_by(Message.tg_chat_id)
        .order_by(media_bytes.desc(), Message.tg_chat_id.asc())
        .limit(limit)
    )
    with session_scope() as db:
        rows = db.execute(stmt).all()
    return [
        {
            "title": row.title,
            "tg_chat_id": row.tg_chat_id,
            "message_count": int(row.message_count),
            "media_count": int(row.media_count),
            "media_bytes": int(row.media_bytes or 0),
        }
        for row in rows
    ]


@router.get("/overview")
def overview() -> dict[str, Any]:
    from vaultpup.web.overview import build_overview

    return build_overview()


@router.get("/storage")
def storage(sources_limit: int = 20) -> dict[str, Any]:
    settings = get_settings()
    svc = get_settings_service()
    media_bytes, media_count = _dir_stats(settings.media_dir)
    local_bytes, local_count = _dir_stats(settings.data_dir / "local")
    backups = _backup_items()
    disk = _disk_usage(settings.data_dir)
    return {
        "data_dir": str(settings.data_dir),
        "db_bytes": _db_bytes(settings.resolved_db_path),
        "media_bytes": media_bytes,
        "media_count": media_count,
        "local_bytes": local_bytes,
        "local_count": local_count,
        "backups_count": len(backups),
        "backups_bytes": sum(item["size"] for item in backups),
        "disk": disk,
        "disk_total": disk["total"] if disk else None,
        "disk_free": disk["free"] if disk else None,
        "disk_used": disk["used"] if disk else None,
        "sources": _source_usage(max(1, min(sources_limit, 100))),
        "quota": {
            "max_disk_mb": svc.get_int("max_disk_mb", 0, minimum=0),
            "max_file_size_mb": svc.get_int(
                "max_file_size_mb", settings.max_file_size_mb, minimum=0
            ),
            "backup_keep": svc.get_int("backup_keep", 7, minimum=1),
        },
    }


@router.get("/storage/report")
def storage_report(limit: int = 20) -> dict[str, Any]:
    from vaultpup.export.storage_report import build_storage_report

    return build_storage_report(limit=limit)


@router.post("/storage/gc")
def storage_gc(
    body: dict[str, Any] | None = None,
    user: str = Depends(require_user),
) -> dict[str, Any]:
    from vaultpup.media.gc import TARGETS as GC_TARGETS
    from vaultpup.media.gc import GcError, gc_storage

    payload = body if isinstance(body, dict) else {}
    dry_run = payload.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise HTTPException(status_code=400, detail="dry_run 必须为布尔值")

    raw_targets = payload.get("targets")
    if raw_targets is None:
        candidates: list[Any] = list(GC_TARGETS)
    elif isinstance(raw_targets, str):
        candidates = [raw_targets]
    elif isinstance(raw_targets, list):
        candidates = raw_targets
    else:
        raise HTTPException(status_code=400, detail="targets 必须为字符串数组")

    targets: list[str] = []
    for item in candidates:
        if not isinstance(item, str):
            raise HTTPException(status_code=400, detail="targets 必须为字符串数组")
        value = item.strip().lower()
        if value not in GC_TARGETS:
            raise HTTPException(status_code=400, detail=f"未知清理目标: {item}")
        if value not in targets:
            targets.append(value)
    if not targets:
        raise HTTPException(status_code=400, detail="至少需要一个清理目标")

    if not dry_run and payload.get("confirm") != "DELETE":
        raise HTTPException(
            status_code=400,
            detail="实际清理必须显式确认 confirm=DELETE",
        )

    try:
        result = gc_storage(dry_run=dry_run, targets=targets)
    except GcError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not dry_run:
        from vaultpup.access import pending as pending_mod

        pending_mod.audit(
            "storage.gc",
            actor=user,
            target="storage",
            detail=(
                f"targets={','.join(targets)} deleted={result['deleted']} "
                f"freed_bytes={result['freed_bytes']}"
            ),
        )
    return {"ok": True, **result}


@router.get("/about")
def about() -> dict[str, Any]:
    from vaultpup.settings.botapi_manager import get_manager

    settings = get_settings()
    python_version = platform.python_version()
    return {
        "version": __version__,
        "license": "MIT",
        "python": python_version,
        "python_version": python_version,
        "sqlite": sqlite3.sqlite_version,
        "sqlite_version": sqlite3.sqlite_version,
        "db_path": str(settings.resolved_db_path),
        "bot_api_binary": get_manager().binary is not None,
        "bot_api_binary_present": get_manager().binary is not None,
        "frontend_version": None,
    }


LOG_SOURCES = {
    "bot-api": ("logs", "bot-api.log"),
    "supervisord": ("logs", "supervisord.log"),
    "uvicorn": ("logs", "uvicorn.log"),
    "app": ("logs", "uvicorn.log"),
}


LOG_LEVELS = ("info", "warning", "error")
LOG_TAIL_BYTES = 64 * 1024
LOG_MAX_LINES = 2000


def _log_filters(lines: int, keyword: str, level: str) -> tuple[int, str, str]:
    try:
        count = int(lines)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="日志行数必须为整数") from exc
    if count < 1 or count > LOG_MAX_LINES:
        raise HTTPException(status_code=400, detail="日志行数必须在 1 到 2000 之间")
    needle = (keyword or "").strip()
    normalized_level = (level or "").strip().lower()
    if normalized_level and normalized_level not in LOG_LEVELS:
        raise HTTPException(status_code=400, detail="日志级别非法")
    return count, needle, normalized_level


def _redact_log(text: str) -> str:
    try:
        svc = get_settings_service()
        for secret in (
            svc.get_secret("api_hash"),
            svc.get_secret("bot_token"),
            svc.get_secret("proxy_url"),
            svc.get_secret("session_secret"),
        ):
            if secret:
                text = text.replace(secret, "***")
    except Exception:  # noqa: BLE001
        pass
    return text


def _collect_log(source: str, lines: int, keyword: str, level: str) -> dict[str, Any]:
    source = (source or "").strip()
    target = LOG_SOURCES.get(source)
    if target is None:
        raise HTTPException(status_code=400, detail="日志来源非法")
    count, needle, normalized_level = _log_filters(lines, keyword, level)
    path = get_settings().data_dir.joinpath(*target)
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - LOG_TAIL_BYTES))
            raw = fh.read()
    except OSError as exc:
        raise HTTPException(status_code=404, detail=f"日志文件不可读: {exc}") from exc
    text = raw.decode("utf-8", errors="replace")
    needle_folded = needle.casefold()
    filtered: list[str] = []
    for row in text.splitlines():
        if needle_folded and needle_folded not in row.casefold():
            continue
        if normalized_level and normalized_level not in row.lower():
            continue
        filtered.append(row)
    matched = len(filtered)
    selected = filtered[-count:]
    content = _redact_log("\n".join(selected))
    return {
        "source": source,
        "lines": count,
        "content": content,
        "matched": matched,
        "returned": len(selected),
        "truncated": size > LOG_TAIL_BYTES or matched > count,
        "keyword": needle,
        "level": normalized_level or None,
    }


@router.get("/logs")
def tail_log(
    source: str = "bot-api",
    lines: int = 200,
    keyword: str = "",
    level: str = "",
) -> dict[str, Any]:
    return _collect_log(source, lines, keyword, level)


@router.get("/logs/download")
def download_log(
    source: str = "bot-api",
    lines: int = 200,
    keyword: str = "",
    level: str = "",
) -> Response:
    payload = _collect_log(source, lines, keyword, level)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"vaultpup-{payload['source']}-{stamp}.log"
    return Response(
        content=payload["content"],
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/backups")
def list_backups() -> dict[str, Any]:
    service = get_settings_service()
    return {
        "items": _backup_items(),
        "last_backup_at": service.get_state("last_backup_at"),
        "last_backup_error": service.get_state("last_backup_error") or None,
    }


@router.post("/backup/preflight")
async def preflight_backup_now(body: dict[str, Any]) -> dict[str, Any]:
    from vaultpup.export.backup import BackupError, preflight_restore

    path = _resolve_backup_name(str(body.get("name") or ""))
    passphrase = _passphrase_from(body)
    try:
        result = await asyncio.to_thread(preflight_restore, path, passphrase=passphrase)
    except BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**result, "name": path.name}


@router.get("/backup/restore/status")
def restore_status() -> dict[str, Any]:
    return _progress_snapshot()


@router.post("/backup/verify")
async def verify_backup_now(body: dict[str, Any]) -> dict[str, Any]:
    from vaultpup.export.backup import BackupError, verify_backup

    path = _resolve_backup_name(str(body.get("name") or ""))
    passphrase = _passphrase_from(body)
    try:
        result = await asyncio.to_thread(verify_backup, path, passphrase=passphrase)
    except BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, **result, "name": path.name}


@router.post("/backup")
async def create_backup_now(body: dict[str, Any] | None = None) -> dict[str, Any]:
    from vaultpup.export.backup import BackupError, create_backup

    payload = body if isinstance(body, dict) else {}
    passphrase = _passphrase_from(payload)
    if not passphrase:
        stored = (get_settings_service().get_secret("backup_passphrase") or "").strip()
        passphrase = stored or None
    try:
        if passphrase:
            path = await asyncio.to_thread(create_backup, passphrase=passphrase)
        else:
            path = await asyncio.to_thread(create_backup)
    except BackupError as exc:
        log.warning("backup_api_failed", error=str(exc))
        get_settings_service().set_state("last_backup_error", str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.warning("backup_api_failed", error=str(exc))
        get_settings_service().set_state("last_backup_error", str(exc))
        raise HTTPException(status_code=500, detail=f"创建备份失败: {exc}") from exc
    service = get_settings_service()
    service.set_state("last_backup_at", datetime.now(timezone.utc).isoformat())
    service.set_state("last_backup_error", "")
    size = path.stat().st_size if path.is_file() else 0
    return {
        "ok": True,
        "path": str(path),
        "name": path.name,
        "size": size,
        "encrypted": path.name.endswith(".tar.gz.enc"),
    }


@router.post("/backup/delete")
async def delete_backup_now(body: dict[str, Any], user: str = Depends(require_user)) -> dict[str, Any]:
    name = str(body.get("name") or "")
    async with _restore_lock:
        path = _resolve_backup_name(name)
        if _progress_snapshot().get("state") in (
            "stop",
            "staging",
            "verify",
            "restore",
        ):
            raise HTTPException(status_code=409, detail="恢复进行中，暂不能删除备份")
        try:
            path.unlink()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除备份失败: {exc}") from exc
    from vaultpup.access import pending as pending_mod

    pending_mod.audit("backup.delete", actor=user, target=path.name)
    log.info("backup_deleted", name=path.name)
    return {"ok": True, "name": path.name}


@router.post("/backup/restore")
async def restore_backup_now(body: dict[str, Any]) -> dict[str, Any]:
    from vaultpup.export.backup import (
        BackupError,
        hot_restore_blockers,
        restore_backup_in_place,
    )
    from vaultpup.web.maintenance import (
        enter_maintenance,
        exit_maintenance,
        wait_for_requests_to_drain,
    )

    path = _resolve_backup_name(str(body.get("name") or ""))
    passphrase = _passphrase_from(body)
    blockers = hot_restore_blockers()
    if blockers:
        reason = "；".join(blockers)
        raise HTTPException(
            status_code=409,
            detail=(
                f"无法安全热恢复：{reason}。"
                "请停止容器后使用 CLI `vaultpup backup restore <归档>` 维护模式恢复。"
            ),
        )

    async with _restore_lock:
        if not path.is_file():
            raise HTTPException(status_code=404, detail="备份不存在")
        _progress_reset(path.name)
        enter_maintenance()
        restore_task: asyncio.Task[dict[str, Any]] | None = None
        try:
            await wait_for_requests_to_drain(keep_current=True, timeout=15.0)
            await _stop_for_restore()
            restore_task = asyncio.create_task(
                asyncio.to_thread(
                    _invoke_restore,
                    restore_backup_in_place,
                    path,
                    passphrase=passphrase,
                    progress=_progress_stage,
                )
            )
            result = await asyncio.shield(restore_task)
        except asyncio.CancelledError:
            if restore_task is None:
                _progress_finish("error", "恢复已取消")
                await _resume_after_failed_restore()
                exit_maintenance()
            else:
                try:
                    await restore_task
                except Exception as exc:  # noqa: BLE001
                    _progress_finish("error", f"恢复失败: {exc}")
                    await _resume_after_failed_restore()
                    exit_maintenance()
                else:
                    _dispose_engine()
                    _progress_finish("done")
            raise
        except BackupError as exc:
            _progress_finish("error", str(exc))
            await _resume_after_failed_restore()
            exit_maintenance()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            _progress_finish("error", f"恢复失败: {exc}")
            await _resume_after_failed_restore()
            exit_maintenance()
            raise HTTPException(status_code=500, detail=f"恢复失败: {exc}") from exc
        _dispose_engine()
        _progress_finish("done")

    return {
        **result,
        "ok": True,
        "name": path.name,
        "maintenance_mode": True,
        "requires_restart": True,
        "message": "恢复已完成并已停止 ingest/worker/bot-api；请重启容器以重新加载数据库。",
    }


@router.get("/settings/export")
def export_settings() -> dict[str, Any]:
    return {
        "version": EXPORT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "settings": get_settings_service().export_plain(),
    }
