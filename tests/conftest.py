"""每个测试使用独立的 /data 目录与全新数据库引擎，避免相互污染。"""

from __future__ import annotations

import pytest

from vaultpup.config import get_settings


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTPUP_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()

    from vaultpup.db import session as session_mod
    from vaultpup.db.models import Base
    from vaultpup.settings import service as service_mod

    service_mod.get_settings_service.cache_clear()
    if session_mod._engine is not None:
        session_mod._engine.dispose()
    session_mod._engine = None
    session_mod._SessionLocal = None
    Base.metadata.create_all(session_mod.get_engine())

    from vaultpup.ingest import bot_ingest

    bot_ingest._account_id = None
    bot_ingest._group_buffers.clear()
    bot_ingest._group_tasks.clear()
    bot_ingest._rate_limiter.clear()

    from vaultpup.sync import worker as worker_mod

    worker_mod._reset_usage_cache()
    worker_mod._last_tmp_cleanup = 0.0
    worker_mod._SEMAPHORES.clear()

    yield

    bot_ingest._group_buffers.clear()
    for task in list(bot_ingest._group_tasks.values()):
        task.cancel()
    bot_ingest._group_tasks.clear()

    if session_mod._engine is not None:
        session_mod._engine.dispose()
    session_mod._engine = None
    session_mod._SessionLocal = None
    get_settings.cache_clear()
    service_mod.get_settings_service.cache_clear()
