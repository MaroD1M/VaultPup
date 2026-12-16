"""调度：增量同步与提醒。TODO(M2/M4) 使用 APScheduler 实现。"""

from __future__ import annotations

from vaultpup.logging import get_logger

log = get_logger(__name__)


async def run_scheduler() -> None:
    log.info("scheduler_started")
    # TODO(M2): 周期性触发 sync 任务
    # TODO(M4): 触发提醒
    while True:
        import asyncio

        await asyncio.sleep(60)
