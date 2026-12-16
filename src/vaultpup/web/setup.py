"""首启引导 API（/api/setup/*）。受一次性令牌保护。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from vaultpup.logging import get_logger
from vaultpup.settings import bootstrap
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import hash_password

log = get_logger(__name__)
router = APIRouter(prefix="/api/setup")


@router.get("/status")
def status() -> dict:
    svc = get_settings_service()
    return {"onboarded": svc.is_onboarded()}


@router.post("/verify")
def verify(body: dict) -> dict:
    if not bootstrap.verify_setup_token(body.get("token", "")):
        raise HTTPException(status_code=403, detail="安装令牌无效")
    return {"ok": True}


@router.post("/complete")
async def complete(body: dict) -> dict:
    if not bootstrap.verify_setup_token(body.get("token", "")):
        raise HTTPException(status_code=403, detail="安装令牌无效")

    from vaultpup.settings.service import ACCESS_MODES

    raw_username = body.get("admin_username")
    if raw_username is not None and not isinstance(raw_username, str):
        raise HTTPException(status_code=400, detail="用户名格式错误")
    username = (raw_username or "").strip()
    password = body.get("admin_password") or ""
    if not isinstance(password, str):
        raise HTTPException(status_code=400, detail="密码格式错误")
    if len(username) < 2 or len(password) < 8:
        raise HTTPException(status_code=400, detail="用户名至少 2 位，密码至少 8 位")

    mode = body.get("access_mode", "personal")
    if not isinstance(mode, str) or mode not in ACCESS_MODES:
        raise HTTPException(status_code=400, detail=f"非法访问模式: {mode}")
    language = body.get("language", "zh")
    language = language if language in ("zh", "en") else "zh"
    admin_tg_id: int | None = None
    if body.get("admin_tg_id"):
        try:
            admin_tg_id = int(body["admin_tg_id"])
        except (TypeError, ValueError):
            admin_tg_id = None

    svc = get_settings_service()
    svc.set_admin(username, hash_password(password))

    for key in ("bot_token", "api_id", "api_hash"):
        value = str(body.get(key) or "").strip()
        if value:
            svc.set_secret(key, value)

    svc.set_access_mode(mode)
    svc.set_plain("language", language)
    if admin_tg_id is not None:
        svc.set_admin_tg_id(admin_tg_id)

    svc.set_onboarded()
    bootstrap.clear_setup_token()

    from vaultpup.runtime import start_background
    from vaultpup.settings.botapi_manager import get_manager

    await get_manager().restart()
    await start_background()

    log.info("onboarding_completed", admin=username, mode=mode)
    return {"ok": True}
