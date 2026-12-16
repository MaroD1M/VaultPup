"""缩略图与视频封面。"""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

from vaultpup.logging import get_logger

log = get_logger(__name__)

try:  # 可选：安装 pillow-heif 时才启用 HEIC 读取
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:  # noqa: BLE001 - 未安装或注册失败都不影响其它格式
    HEIF_AVAILABLE = False


def _temp_target(dest: Path) -> Path:
    return dest.with_name(f".{dest.stem}.tmp-{uuid.uuid4().hex}{dest.suffix}")


def image_thumb(src: Path, dest: Path, max_px: int = 512) -> Path:
    from PIL import Image

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_target(dest)
    try:
        with Image.open(src) as opened:
            image = opened.convert("RGBA") if opened.mode in ("P", "RGBA", "LA") else opened.convert("RGB")
            image.thumbnail((max_px, max_px))
            image.save(tmp, format="WEBP", quality=82)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def video_thumb(
    src: Path, dest: Path, at_sec: int = 1, max_px: int = 512, threads: int = 0
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_target(dest)
    cmd = ["ffmpeg", "-nostdin", "-y"]
    if threads > 0:
        cmd.extend(["-threads", str(threads)])
    cmd.extend([
        "-ss", str(at_sec), "-i", str(src),
        "-frames:v", "1", "-vf", f"scale={max_px}:-1", str(tmp),
    ])
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def video_gif(src: Path, dest: Path, max_px: int = 512, threads: int = 0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_target(dest)
    cmd = ["ffmpeg", "-nostdin", "-y"]
    if threads > 0:
        cmd.extend(["-threads", str(threads)])
    cmd.extend([
        "-i", str(src),
        "-vf", f"fps=12,scale={max_px}:-1:flags=lanczos",
        "-loop", "0", str(tmp),
    ])
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def image_gif(src: Path, dest: Path, max_px: int = 512) -> Path:
    from PIL import Image

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_target(dest)
    try:
        with Image.open(src) as opened:
            image = opened.convert("RGBA")
            image.thumbnail((max_px, max_px))
            image.convert("P", palette=Image.Palette.ADAPTIVE).save(tmp, format="GIF")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def pdf_thumb(src: Path, dest: Path, max_px: int = 512) -> Path:
    """渲染 PDF 首页为 WebP；加密/损坏文件抛出异常由调用方降级。"""
    import pypdfium2 as pdfium

    dest.parent.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(str(src))
    try:
        page = document[0]
        try:
            width, height = page.get_size()
            longest = max(float(width), float(height), 1.0)
            scale = max(float(max_px) / longest, 0.01)
            bitmap = page.render(scale=scale)
            try:
                image = bitmap.to_pil()
                image.thumbnail((max_px, max_px))
                image.convert("RGB").save(dest, format="WEBP", quality=82)
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        document.close()
    return dest
