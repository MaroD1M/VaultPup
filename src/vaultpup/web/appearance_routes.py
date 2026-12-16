"""跨设备外观设置 API：壁纸模式、自定义图片与自定义效果。"""

from __future__ import annotations

import asyncio
import hashlib
import io
import mimetypes
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError

from vaultpup.config import get_settings
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user

router = APIRouter(prefix="/api/appearance", dependencies=[Depends(require_user)])

MAX_WALLPAPER_BYTES = int(1.5 * 1024 * 1024)
WALLPAPERS = ("none", "grid", "dots", "soft", "waves", "aurora", "paper", "custom")
ACCENTS = ("blue", "teal", "violet", "rose", "amber", "emerald")
DENSITIES = ("comfortable", "compact")
FITS = ("cover", "contain", "tile")
_FORMAT_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}
_EXT_FORMATS = set(_FORMAT_EXT.values())
_WALLPAPER_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_LEGACY_LOCK = threading.Lock()


def _legacy_dir() -> Path:
    return get_settings().data_dir / "profile" / "wallpaper"


def _legacy_files() -> list[Path]:
    directory = _legacy_dir()
    if not directory.is_dir():
        return []
    return [path for path in directory.glob("wallpaper.*") if path.is_file()]


def _library_dir() -> Path:
    path = get_settings().data_dir / "profile" / "wallpapers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _find_library_file(wallpaper_id: str) -> Path | None:
    if not _WALLPAPER_ID_RE.fullmatch(wallpaper_id):
        return None
    directory = _library_dir().resolve()
    for path in directory.glob(f"{wallpaper_id}.*"):
        if not path.is_file() or path.suffix.lower() not in _EXT_FORMATS:
            continue
        resolved_path = path.resolve()
        if resolved_path.parent == directory:
            return resolved_path
    return None


def _migrate_legacy() -> None:
    with _LEGACY_LOCK:
        legacy = [path for path in _legacy_files() if path.suffix.lower() in _EXT_FORMATS]
        if not legacy:
            return
        svc = get_settings_service()
        directory = _library_dir()
        keep_id = ""
        for src in legacy:
            try:
                data = src.read_bytes()
            except (OSError, FileNotFoundError):
                continue
            wallpaper_id = hashlib.sha256(data).hexdigest()[:32]
            destination = directory / f"{wallpaper_id}{src.suffix.lower()}"
            try:
                if destination.exists():
                    src.unlink(missing_ok=True)
                else:
                    os.replace(src, destination)
            except FileNotFoundError:
                pass
            except OSError:
                continue
            if not keep_id:
                keep_id = wallpaper_id
    if (
        keep_id
        and not (svc.get_plain("appearance_wallpaper_id") or "").strip()
        and not (svc.get_plain("appearance_custom_url") or "").strip()
    ):
        svc.set_plain("appearance_wallpaper_id", keep_id)
        svc.set_plain("appearance_wallpaper_version", keep_id)


def _current_file() -> Path | None:
    _migrate_legacy()
    selected = (get_settings_service().get_plain("appearance_wallpaper_id") or "").strip()
    if not selected:
        return None
    return _find_library_file(selected)


def _active_library_id() -> str:
    svc = get_settings_service()
    if (svc.get_plain("appearance_wallpaper") or "grid") != "custom":
        return ""
    if (svc.get_plain("appearance_custom_url") or "").strip():
        return ""
    selected = (svc.get_plain("appearance_wallpaper_id") or "").strip()
    return selected if _find_library_file(selected) is not None else ""


def _wallpaper_list() -> list[dict[str, Any]]:
    _migrate_legacy()
    directory = _library_dir()
    active_id = _active_library_id()
    entries: list[tuple[int, dict[str, Any]]] = []
    for path in directory.iterdir():
        if not path.is_file() or path.suffix.lower() not in _EXT_FORMATS:
            continue
        wallpaper_id = path.stem
        if not _WALLPAPER_ID_RE.fullmatch(wallpaper_id):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        entries.append(
            (
                stat.st_mtime_ns,
                {
                    "id": wallpaper_id,
                    "url": f"/api/appearance/wallpapers/{wallpaper_id}",
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "active": wallpaper_id == active_id,
                },
            )
        )
    entries.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in entries]


def _is_valid_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _int_in(value: Any, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number < minimum or number > maximum:
        return None
    return number


def _state() -> dict:
    svc = get_settings_service()
    external = (svc.get_plain("appearance_custom_url") or "").strip()
    file = _current_file()
    custom_url = external
    wallpaper_id = ""
    if not custom_url and file is not None:
        wallpaper_id = file.stem
        version = (
            svc.get_plain("appearance_wallpaper_version")
            or wallpaper_id
            or str(int(file.stat().st_mtime_ns))
        )
        custom_url = f"/api/appearance/wallpaper?v={version}"
    return {
        "configured": svc.get_plain("appearance_configured") == "1",
        "wallpaper": svc.get_plain("appearance_wallpaper") or "grid",
        "accent": svc.get_plain("appearance_accent") or "blue",
        "density": svc.get_plain("appearance_density") or "comfortable",
        "blur": int(svc.get_plain("appearance_custom_blur") or 0),
        "opacity": int(svc.get_plain("appearance_custom_opacity") or 100),
        "dim": int(svc.get_plain("appearance_custom_dim") or 0),
        "fit": svc.get_plain("appearance_custom_fit") or "cover",
        "custom_url": custom_url,
        "wallpaper_id": wallpaper_id,
    }


@router.get("")
def read_appearance() -> dict:
    return _state()


@router.put("")
def update_appearance(body: dict) -> dict:
    svc = get_settings_service()
    updates: dict[str, str] = {}
    for key, allowed in (
        ("wallpaper", WALLPAPERS),
        ("accent", ACCENTS),
        ("density", DENSITIES),
        ("fit", FITS),
    ):
        if key in body:
            value = str(body.get(key) or "")
            if value not in allowed:
                raise HTTPException(status_code=400, detail=f"非法外观设置: {key}")
            column = {
                "wallpaper": "appearance_wallpaper",
                "accent": "appearance_accent",
                "density": "appearance_density",
                "fit": "appearance_custom_fit",
            }[key]
            updates[column] = value
    for key, column, minimum, maximum in (
        ("blur", "appearance_custom_blur", 0, 24),
        ("opacity", "appearance_custom_opacity", 10, 100),
        ("dim", "appearance_custom_dim", 0, 80),
    ):
        if key in body:
            number = _int_in(body.get(key), minimum, maximum)
            if number is None:
                raise HTTPException(status_code=400, detail=f"非法外观设置: {key}")
            updates[column] = str(number)

    if "custom_url" in body:
        value = str(body.get("custom_url") or "").strip()
        if value and not _is_valid_url(value):
            raise HTTPException(status_code=400, detail="自定义壁纸地址必须是 http(s) URL")
        updates["appearance_custom_url"] = value
        updates["appearance_wallpaper_id"] = ""
        updates["appearance_wallpaper_version"] = ""

    for key, value in updates.items():
        svc.set_plain(key, value)
    svc.set_plain("appearance_configured", "1")
    return _state()


@router.get("/wallpaper")
def get_wallpaper() -> FileResponse:
    file = _current_file()
    if file is None:
        raise HTTPException(status_code=404, detail="未设置自定义壁纸")
    mime = mimetypes.guess_type(str(file))[0] or "application/octet-stream"
    return FileResponse(
        file,
        media_type=mime,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/wallpapers")
def list_wallpapers() -> dict:
    active_id = _active_library_id()
    return {"items": _wallpaper_list(), "active_id": active_id or None}


@router.get("/wallpapers/{wallpaper_id}")
def get_library_wallpaper(wallpaper_id: str) -> FileResponse:
    file = _find_library_file(wallpaper_id)
    if file is None:
        raise HTTPException(status_code=404, detail="壁纸不存在")
    mime = mimetypes.guess_type(str(file))[0] or "application/octet-stream"
    return FileResponse(
        file,
        media_type=mime,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/wallpapers/{wallpaper_id}/select")
def select_wallpaper(wallpaper_id: str) -> dict:
    if _find_library_file(wallpaper_id) is None:
        raise HTTPException(status_code=404, detail="壁纸不存在")
    svc = get_settings_service()
    svc.set_plain("appearance_wallpaper_id", wallpaper_id)
    svc.set_plain("appearance_custom_url", "")
    svc.set_plain("appearance_wallpaper_version", wallpaper_id)
    svc.set_plain("appearance_wallpaper", "custom")
    svc.set_plain("appearance_configured", "1")
    return _state()


@router.delete("/wallpapers/{wallpaper_id}")
def delete_wallpaper(wallpaper_id: str) -> dict:
    file = _find_library_file(wallpaper_id)
    if file is None:
        raise HTTPException(status_code=404, detail="壁纸不存在")
    svc = get_settings_service()
    active = (svc.get_plain("appearance_wallpaper_id") or "").strip() == wallpaper_id
    try:
        file.unlink(missing_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="删除壁纸失败") from exc
    if active:
        svc.set_plain("appearance_wallpaper_id", "")
        svc.set_plain("appearance_wallpaper_version", "")
        if (
            (svc.get_plain("appearance_wallpaper") or "grid") == "custom"
            and not (svc.get_plain("appearance_custom_url") or "").strip()
        ):
            svc.set_plain("appearance_wallpaper", "grid")
    return {"ok": True, **_state()}


def _process_wallpaper(data: bytes) -> tuple[bytes, str]:
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width < 16 or opened.height < 16:
                raise HTTPException(status_code=400, detail="图片尺寸过小")
            if opened.width * opened.height > 40_000_000:
                raise HTTPException(status_code=400, detail="图片尺寸过大")
            fmt = (opened.format or "").upper()
            if fmt not in _FORMAT_EXT:
                raise HTTPException(status_code=400, detail="仅支持 JPEG/PNG/WebP/GIF 图片")
            animated = bool(getattr(opened, "is_animated", False))
            if not animated and fmt in ("JPEG", "PNG", "WEBP"):
                image = ImageOps.exif_transpose(opened)
                if fmt == "JPEG" and image.mode not in ("RGB", "L"):
                    image = image.convert("RGB")
                elif fmt == "WEBP" and image.mode == "P":
                    image = image.convert("RGBA")
                elif fmt == "PNG" and image.mode == "P":
                    image = image.convert("RGBA")
                buffer = io.BytesIO()
                image.save(buffer, fmt, quality=88, optimize=True)
                processed = buffer.getvalue()
                if len(processed) > MAX_WALLPAPER_BYTES:
                    raise HTTPException(status_code=413, detail="图片需小于 1.5MB")
                return processed, fmt
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="无法识别图片格式") from exc
    return data, fmt


def _store_wallpaper(data: bytes, extension: str, wallpaper_id: str) -> None:
    directory = _library_dir()
    destination = directory / f"{wallpaper_id}{extension}"
    if not destination.is_file():
        tmp = directory / f".{wallpaper_id}{extension}.tmp-{uuid.uuid4().hex}"
        try:
            tmp.write_bytes(data)
            os.replace(tmp, destination)
        finally:
            tmp.unlink(missing_ok=True)


@router.put("/wallpaper")
async def upload_wallpaper(file: UploadFile = File(...)) -> dict:
    data = await file.read(MAX_WALLPAPER_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="请选择壁纸图片")
    if len(data) > MAX_WALLPAPER_BYTES:
        raise HTTPException(status_code=413, detail="图片需小于 1.5MB")

    data, fmt = await asyncio.to_thread(_process_wallpaper, data)
    _migrate_legacy()
    extension = _FORMAT_EXT[fmt]
    wallpaper_id = hashlib.sha256(data).hexdigest()[:32]
    await asyncio.to_thread(_store_wallpaper, data, extension, wallpaper_id)

    svc = get_settings_service()
    svc.set_plain("appearance_wallpaper_id", wallpaper_id)
    svc.set_plain("appearance_custom_url", "")
    svc.set_plain("appearance_wallpaper_version", wallpaper_id)
    svc.set_plain("appearance_wallpaper", "custom")
    svc.set_plain("appearance_configured", "1")
    return _state()
