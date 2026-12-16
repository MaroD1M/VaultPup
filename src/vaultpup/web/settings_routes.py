"""设置 API：明文设置、机密（加密入库）、连接测试。"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from vaultpup.access import pending as pending_mod
from vaultpup.config import get_settings
from vaultpup.settings.botapi_manager import (
    OFFICIAL_DOWNLOAD_LIMIT_MB,
    OFFICIAL_DOWNLOAD_LIMIT_NOTE,
    get_manager,
)
from vaultpup.settings.proxy import (
    ProxyError,
    parse_proxy_url,
    proxychains_binary,
    write_proxychains_config,
)
from vaultpup.settings.service import PLAIN_KEYS as PLAIN_KEYS
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/settings", dependencies=[Depends(require_user)])


def _audit_settings(action: str, actor: str, *, target: str | None = None, **summary) -> None:
    pending_mod.audit(
        action, actor=actor, target=target,
        detail=json.dumps(summary, ensure_ascii=False, sort_keys=True),
    )


def _masked_proxy(scheme: str, host: str, port: int) -> str:
    return f"{scheme}://{host}:{port}"


@router.get("")
def read_settings() -> dict:
    return get_settings_service().masked_settings()


@router.put("")
def update_settings(body: dict, user: str = Depends(require_user)) -> dict:
    svc = get_settings_service()
    result = svc.import_plain(body)
    if result["applied"] or result["skipped"]:
        _audit_settings(
            "settings.update", user, target="settings",
            applied=result["applied"], skipped=result["skipped"],
        )
    return svc.masked_settings()


async def _restart_after_change(*, verify: bool = False) -> bool:
    # 凭据/代理变更 -> 重建 Bot 会话 + 热重启 Local Bot API 子进程
    from vaultpup.ingest import bot_ingest
    from vaultpup.runtime import start_background

    await bot_ingest.stop()
    try:
        ok = await get_manager().restart()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"bot-api 重启失败: {exc}") from exc
    await start_background()
    if not verify:
        return ok
    # 给子进程一点启动/失败时间，避免代理配置错误时静默“已保存”
    await asyncio.sleep(1.0)
    return ok and get_manager().is_running()


@router.put("/secrets")
async def update_secrets(body: dict, user: str = Depends(require_user)) -> dict:
    svc = get_settings_service()
    keys: list[str] = []
    credential_changed = False
    for key in ("bot_token", "api_id", "api_hash"):
        value = str(body.get(key) or "").strip()
        if value:
            svc.set_secret(key, value)
            keys.append(key)
            credential_changed = True
    backup_passphrase = body.get("backup_passphrase")
    if isinstance(backup_passphrase, str) and backup_passphrase.strip():
        if len(backup_passphrase) > 256:
            raise HTTPException(status_code=400, detail="备份密码过长")
        svc.set_secret("backup_passphrase", backup_passphrase)
        keys.append("backup_passphrase")
    if keys:
        _audit_settings("settings.secrets.update", user, target="secrets", keys=keys)
    if credential_changed:
        await _restart_after_change()
    return svc.masked_settings()


async def _probe_proxy(url: str) -> dict:
    try:
        config = parse_proxy_url(url)
    except ProxyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    wrapper = proxychains_binary()
    curl = shutil.which("curl")
    if wrapper is None:
        raise HTTPException(status_code=400, detail="镜像未安装 proxychains4")
    if curl is None:
        raise HTTPException(status_code=400, detail="镜像未安装 curl")
    directory = get_settings().data_dir / "bot-api"
    directory.mkdir(parents=True, exist_ok=True)
    fd, raw_path = tempfile.mkstemp(prefix="proxy-test-", suffix=".conf", dir=directory)
    path = Path(raw_path)
    try:
        import os

        with os.fdopen(fd, "wb") as handle:
            handle.write(b"")
        write_proxychains_config(config, path)
        proc = await asyncio.create_subprocess_exec(
            wrapper,
            "-q",
            "-f",
            str(path),
            curl,
            "-m",
            "10",
            "-sS",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            "https://api.telegram.org",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=14)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return {"ok": False, "http_status": None, "error": "代理连接超时"}
        status = stdout.decode("utf-8", errors="replace").strip()
        error = stderr.decode("utf-8", errors="replace").strip()[:500]
        ok = proc.returncode == 0 and status.startswith(("2", "3"))
        return {
            "ok": ok,
            "http_status": status or None,
            "error": None if ok else (error or f"curl exit={proc.returncode}"),
        }
    finally:
        path.unlink(missing_ok=True)


@router.post("/proxy/test")
async def probe_proxy(body: dict) -> dict:
    url = str(body.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="代理 URL 为空")
    return await _probe_proxy(url)


@router.put("/proxy")
async def update_proxy(body: dict, user: str = Depends(require_user)) -> dict:
    svc = get_settings_service()
    url = str(body.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="代理 URL 为空")
    try:
        config = parse_proxy_url(url)
    except ProxyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if proxychains_binary() is None:
        raise HTTPException(status_code=400, detail="镜像未安装 proxychains4，无法启用代理")
    svc.set_secret("proxy_url", url)
    _audit_settings(
        "settings.proxy.set", user, target="proxy",
        endpoint=_masked_proxy(config.scheme, config.host, config.port),
    )
    if not await _restart_after_change(verify=True):
        raise HTTPException(
            status_code=502,
            detail="代理已保存，但 bot-api 启动失败或已退出；请检查代理可达性与容器日志",
        )
    return svc.masked_settings()


@router.delete("/proxy")
async def clear_proxy(user: str = Depends(require_user)) -> dict:
    svc = get_settings_service()
    svc.delete_secret("proxy_url")
    _audit_settings("settings.proxy.clear", user, target="proxy")
    if not await _restart_after_change(verify=True):
        raise HTTPException(
            status_code=502,
            detail="代理已清除，但 bot-api 未成功启动；请检查容器日志",
        )
    return svc.masked_settings()


@router.post("/test")
async def test_connection() -> dict:
    svc = get_settings_service()
    creds = svc.get_bot_credentials()
    has_bot = bool(creds["bot_token"])
    has_api = bool(creds["api_id"] and creds["api_hash"])
    manager = get_manager()
    running = manager.is_running()
    fallback = manager.is_official_fallback()
    mode = manager.mode()
    service_ready = running or fallback

    telegram_ok = False
    telegram_error: str | None = None
    bot_username: str | None = None
    if not service_ready:
        telegram_error = "Local Bot API 未运行，且未启用官方 Bot API 回退"
    elif not has_bot:
        telegram_error = "Bot Token 未配置，无法连接官方 Bot API"
    elif running and not has_api:
        telegram_error = "Local Bot API 需要 API ID/Hash，但凭据未配置"
    else:
        try:
            from vaultpup.ingest.bot_ingest import get_bot

            bot = await get_bot()
            if bot is None:
                telegram_error = "Bot 未就绪"
            else:
                me = await asyncio.wait_for(bot.get_me(), timeout=10)
                telegram_ok = True
                bot_username = getattr(me, "username", None)
        except Exception as exc:  # noqa: BLE001
            telegram_error = str(exc)[:300]

    return {
        "bot_token": has_bot,
        "api_credentials": has_api,
        "mode": mode,
        "api_base": manager.active_api_base(),
        "official_fallback": fallback,
        "fallback_available": manager.fallback_available(),
        "download_limit_mb": OFFICIAL_DOWNLOAD_LIMIT_MB if fallback else None,
        "download_limit_note": OFFICIAL_DOWNLOAD_LIMIT_NOTE if fallback else None,
        "bot_api_running": running,
        "binary_present": manager.binary is not None,
        "proxy_configured": bool(svc.get_secret("proxy_url")),
        "proxychains_present": proxychains_binary() is not None,
        "telegram_ok": telegram_ok,
        "telegram_error": telegram_error,
        "bot_username": bot_username,
        "bot_api_error": None if running else manager.last_error(),
        "bot_api_log": str(manager.log_path),
    }


@router.post("/import")
def import_settings(body: dict, user: str = Depends(require_user)) -> dict:
    payload = body.get("settings") if isinstance(body.get("settings"), dict) else body
    try:
        result = get_settings_service().import_plain(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result["applied"] or result["skipped"]:
        _audit_settings(
            "settings.import", user, target="settings",
            applied=result["applied"], skipped=result["skipped"],
        )
    return {"applied": result["applied"], "skipped": result["skipped"]}


@router.get("/trash/purge/preview")
def preview_trash_purge() -> dict:
    from vaultpup.db import repository

    svc = get_settings_service()
    days = svc.get_int("trash_retention_days", 0, minimum=0, maximum=3650)
    result = repository.purge_expired_trash(days, dry_run=True)
    return {"ok": True, **result}


@router.post("/trash/purge")
def purge_trash(body: dict | None = None, user: str = Depends(require_user)) -> dict:
    from vaultpup.db import repository

    payload = body if isinstance(body, dict) else {}
    dry_run = payload.get("dry_run", False)
    if not isinstance(dry_run, bool):
        raise HTTPException(status_code=400, detail="dry_run 必须为布尔值")
    if not dry_run and payload.get("confirm") != "PURGE":
        raise HTTPException(
            status_code=400,
            detail="实际清理必须显式确认 confirm=PURGE",
        )
    svc = get_settings_service()
    days = svc.get_int("trash_retention_days", 0, minimum=0, maximum=3650)
    result = repository.purge_expired_trash(days, dry_run=dry_run)
    if not dry_run:
        _audit_settings(
            "trash.manual_purge",
            user,
            target="trash",
            retention_days=days,
            messages=result["purged"],
            files=result["deleted_files"],
            shares=result["share_links"],
            failed=result["failed"],
        )
    return {"ok": True, **result}
