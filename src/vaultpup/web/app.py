"""FastAPI 应用工厂。`app` 供 uvicorn 引用：vaultpup.web.app:app。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware

from vaultpup.config import get_settings
from vaultpup.logging import configure_logging, get_logger
from vaultpup.web.csrf import CSRFMiddleware
from vaultpup.web.maintenance import MaintenanceMiddleware
from vaultpup.web.routes import router

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, json=True)
    try:
        from vaultpup.db.migrate import upgrade

        await asyncio.to_thread(upgrade)
    except Exception as exc:  # noqa: BLE001
        log.error("db_upgrade_failed_at_startup", error=str(exc))
        raise RuntimeError(f"数据库迁移失败，拒绝启动: {exc}") from exc

    try:
        from vaultpup.settings.service import get_settings_service

        svc = get_settings_service()
        svc.ensure_admin_user()
        should_start = svc.is_onboarded()
        if not should_start:
            try:
                from vaultpup.settings.bootstrap import import_env_if_possible

                should_start = import_env_if_possible()
            except Exception as exc:  # noqa: BLE001 - 导入失败时回退 /setup
                log.warning("env_import_failed", error=str(exc))
                should_start = False
        if should_start:
            from vaultpup.runtime import start_background
            from vaultpup.settings.botapi_manager import get_manager

            await get_manager().start()
            await start_background()
        else:
            from vaultpup.settings.bootstrap import ensure_setup_token

            ensure_setup_token()
    except Exception as exc:  # noqa: BLE001
        log.warning("startup_init_failed", error=str(exc))

    log.info("app_started")
    try:
        yield
    finally:
        try:
            from vaultpup.runtime import stop_background

            await stop_background()
        except Exception:  # noqa: BLE001
            pass
        try:
            from vaultpup.settings.botapi_manager import get_manager

            await get_manager().stop()
        except Exception:  # noqa: BLE001
            pass
        log.info("app_stopped")


def create_app() -> FastAPI:
    app = FastAPI(title="VaultPup", version="0.1.2", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    app.add_middleware(CSRFMiddleware)
    app.add_middleware(MaintenanceMiddleware)
    app.include_router(router)
    return app


app = create_app()
