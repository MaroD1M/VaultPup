"""贴纸转码：TGS(Lottie) → WebP/GIF；WebM/WebP 直接透出。"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from vaultpup.logging import get_logger

log = get_logger(__name__)


def tgs_to_image(src: Path, dest: Path, fmt: str = "webp") -> Path:
    """使用 rlottie-python 渲染 TGS。失败抛异常由上层降级为静态首帧。"""
    from rlottie_python import LottieAnimation

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.tmp-{uuid.uuid4().hex}{dest.suffix}")
    try:
        with LottieAnimation.from_tgs(str(src)) as anim:
            anim.save_animation(str(tmp))
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    log.info("tgs_converted", dest=str(dest), fmt=fmt)
    return dest


def normalize_sticker(src: Path, dest_dir: Path, media_id: int, sticker_format: str, target: str = "webp") -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    if sticker_format == "tgs":
        return tgs_to_image(src, dest_dir / f"{media_id}.{target}", target)
    if sticker_format == "webm":
        return src  # 前端 <video> 直接播放
    return src      # static webp
