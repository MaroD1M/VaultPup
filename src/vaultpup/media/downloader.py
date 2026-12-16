"""媒体下载（仅 Bot 身份）。

Local Bot API `getFile` 返回容器内本地绝对路径，直接复制后交给去重。
"""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from pathlib import Path

from vaultpup.logging import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class DownloadResult:
    tmp_path: Path
    size: int


async def download_from_local_path(local_path: str, tmp_dir: Path, name: str | None = None) -> DownloadResult:
    """Local Bot API 给出的是容器内绝对路径；复制到临时目录后交给 dedup。"""
    src = Path(local_path)
    if not src.is_file():
        raise FileNotFoundError(f"Local Bot API 文件不存在: {local_path}")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dst = tmp_dir / (name or src.name)
    await asyncio.to_thread(shutil.copyfile, src, dst)
    return DownloadResult(tmp_path=dst, size=dst.stat().st_size)



