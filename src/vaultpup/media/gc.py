"""媒体垃圾回收：扫描并清理孤儿 blob 与未引用缩略图。"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select

from vaultpup.config import get_settings
from vaultpup.db.models import (
    Avatar,
    CustomEmoji,
    LocalAttachment,
    LocalThreadAttachment,
    Media,
)
from vaultpup.db.session import session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

TARGETS = (
    "orphans",
    "thumbs",
    "local",
    "stickers",
    "avatars",
    "custom_emojis",
)


class GcError(RuntimeError):
    """扫描或清理媒体失败。"""


def _basenames(values: Iterable[str | None]) -> set[str]:
    return {Path(value).name for value in values if value}


def referenced_blob_names() -> set[str]:
    try:
        with session_scope() as db:
            names = _basenames(db.scalars(select(Media.sha256)))
            names |= _basenames(db.scalars(select(Media.blob_path)))
            names |= _basenames(db.scalars(select(CustomEmoji.blob_path)))
    except Exception as exc:  # noqa: BLE001 - 读取失败时绝不能误删
        raise GcError(f"读取媒体引用失败，已中止清理: {exc}") from exc
    return names


def referenced_thumb_names() -> set[str]:
    try:
        with session_scope() as db:
            names = _basenames(db.scalars(select(Media.thumb_path)))
            names |= _basenames(db.scalars(select(CustomEmoji.thumb_path)))
            names |= _basenames(db.scalars(select(Avatar.thumb_path)))
    except Exception as exc:  # noqa: BLE001 - 读取失败时绝不能误删
        raise GcError(f"读取缩略图引用失败，已中止清理: {exc}") from exc
    return names


def _target_dir(target: str) -> Path:
    if target == "local":
        return get_settings().data_dir / "local"
    names = {
        "orphans": "blobs",
        "thumbs": "thumbs",
        "stickers": "stickers",
        "avatars": "avatars",
        "custom_emojis": "custom_emojis",
    }
    name = names.get(target, target)
    return get_settings().media_dir / name


def _referenced_dirs_names() -> dict[str, set[str]]:
    try:
        with session_scope() as db:
            avatars: set[str] = set()
            for value in db.scalars(select(Avatar.blob_path)):
                if value:
                    avatars.add(Path(value).name)
            for value in db.scalars(select(Avatar.thumb_path)):
                if value:
                    avatars.add(Path(value).name)
            emojis: set[str] = set()
            for value in db.scalars(select(CustomEmoji.blob_path)):
                if value:
                    emojis.add(Path(value).name)
            for value in db.scalars(select(CustomEmoji.thumb_path)):
                if value:
                    emojis.add(Path(value).name)
            stickers: set[str] = {
                str(media_id)
                for media_id in db.scalars(select(Media.id).where(Media.kind == "sticker"))
            }
    except Exception as exc:  # noqa: BLE001 - 读取失败时绝不能误删
        raise GcError(f"读取目录引用失败，已中止清理: {exc}") from exc
    return {"avatars": avatars, "custom_emojis": emojis, "stickers": stickers}


def referenced_local_paths() -> set[str]:
    try:
        with session_scope() as db:
            values = list(db.scalars(select(LocalAttachment.storage_path)))
            values += list(db.scalars(select(LocalAttachment.thumb_path)))
            values += list(db.scalars(select(LocalThreadAttachment.storage_path)))
            values += list(db.scalars(select(LocalThreadAttachment.thumb_path)))
    except Exception as exc:  # noqa: BLE001 - 读取失败时绝不能误删
        raise GcError(f"读取本地附件引用失败，已中止清理: {exc}") from exc
    return {str(Path(value).resolve()) for value in values if value}


def _walk_local_orphans(referenced: set[str]) -> tuple[dict[str, Any], list[tuple[Path, int]]]:
    root = _target_dir("local")
    stats: dict[str, Any] = {"total": 0, "referenced": 0, "orphan": 0, "orphan_bytes": 0}
    orphans: list[tuple[Path, int]] = []
    if not root.is_dir():
        return stats, orphans
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        stats["total"] += 1
        if str(path.resolve()) in referenced:
            stats["referenced"] += 1
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        stats["orphan"] += 1
        stats["orphan_bytes"] += size
        orphans.append((path, size))
    return stats, orphans


def scan_local_orphans(*, limit: int | None = None) -> dict[str, Any]:
    stats, orphans = _walk_local_orphans(referenced_local_paths())
    stats["items"] = _orphan_items(orphans, limit)
    return stats


def _walk_orphans(
    directory: Path, referenced: set[str]
) -> tuple[dict[str, Any], list[tuple[Path, int]]]:
    stats: dict[str, Any] = {
        "total": 0,
        "referenced": 0,
        "orphan": 0,
        "orphan_bytes": 0,
    }
    orphans: list[tuple[Path, int]] = []
    if not directory.is_dir():
        return stats, orphans
    try:
        paths = [path for path in directory.iterdir() if path.is_file()]
    except OSError as exc:
        raise GcError(f"扫描目录失败 {directory}: {exc}") from exc

    for path in sorted(paths, key=lambda item: item.name):
        stats["total"] += 1
        if path.name in referenced:
            stats["referenced"] += 1
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        stats["orphan"] += 1
        stats["orphan_bytes"] += size
        orphans.append((path, size))
    return stats, orphans


def _walk_stem_orphans(
    directory: Path, referenced_stems: set[str]
) -> tuple[dict[str, Any], list[tuple[Path, int]]]:
    stats: dict[str, Any] = {
        "total": 0,
        "referenced": 0,
        "orphan": 0,
        "orphan_bytes": 0,
    }
    orphans: list[tuple[Path, int]] = []
    if not directory.is_dir():
        return stats, orphans
    try:
        paths = [path for path in directory.iterdir() if path.is_file()]
    except OSError as exc:
        raise GcError(f"扫描目录失败 {directory}: {exc}") from exc
    for path in sorted(paths, key=lambda item: item.name):
        stats["total"] += 1
        if path.stem in referenced_stems:
            stats["referenced"] += 1
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        stats["orphan"] += 1
        stats["orphan_bytes"] += size
        orphans.append((path, size))
    return stats, orphans


def _orphan_items(orphans: list[tuple[Path, int]], limit: int | None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [
        {"name": path.name, "size": size} for path, size in orphans
    ]
    items.sort(key=lambda item: (-int(item["size"]), str(item["name"])))
    if limit is not None:
        items = items[: max(0, int(limit))]
    return items


def scan_orphan_blobs(*, limit: int | None = None) -> dict[str, Any]:
    referenced = referenced_blob_names()
    stats, orphans = _walk_orphans(_target_dir("orphans"), referenced)
    stats["items"] = _orphan_items(orphans, limit)
    return stats


def scan_orphan_thumbs(*, limit: int | None = None) -> dict[str, Any]:
    referenced = referenced_thumb_names()
    stats, orphans = _walk_orphans(_target_dir("thumbs"), referenced)
    stats["items"] = _orphan_items(orphans, limit)
    return stats


def _normalize_targets(targets: Iterable[str]) -> list[str]:
    selected: list[str] = []
    for target in targets:
        value = str(target).strip().lower()
        if value not in TARGETS:
            raise GcError(f"未知清理目标: {target}")
        if value not in selected:
            selected.append(value)
    if not selected:
        raise GcError("至少需要一个清理目标")
    return selected


def gc_storage(
    *,
    dry_run: bool = True,
    targets: Iterable[str] = TARGETS,
    item_limit: int = 100,
    min_age_seconds: float = 60.0,
) -> dict[str, Any]:
    selected = _normalize_targets(targets)
    result: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "targets": selected,
        "scanned": 0,
        "deleted": 0,
        "freed_bytes": 0,
    }
    referenced_dirs = (
        _referenced_dirs_names()
        if any(t in ("avatars", "custom_emojis", "stickers") for t in selected)
        else {}
    )
    now = time.time()
    for target in selected:
        if target == "local":
            stats, orphans = _walk_local_orphans(referenced_local_paths())
        elif target == "orphans":
            stats, orphans = _walk_orphans(_target_dir(target), referenced_blob_names())
        elif target == "thumbs":
            stats, orphans = _walk_orphans(_target_dir(target), referenced_thumb_names())
        elif target == "stickers":
            stats, orphans = _walk_stem_orphans(
                _target_dir(target), referenced_dirs.get("stickers", set())
            )
        else:
            stats, orphans = _walk_orphans(
                _target_dir(target), referenced_dirs.get(target, set())
            )
        deleted = 0
        freed = 0
        skipped_recent = 0
        if not dry_run:
            for path, size in orphans:
                if min_age_seconds > 0:
                    try:
                        age = now - path.stat().st_mtime
                    except OSError:
                        continue
                    if age < min_age_seconds:
                        skipped_recent += 1
                        continue
                try:
                    path.unlink()
                except OSError as exc:
                    log.warning("media_gc_delete_failed", path=str(path), error=str(exc))
                    continue
                deleted += 1
                freed += size
        stats["deleted"] = deleted
        stats["freed_bytes"] = freed
        stats["skipped_recent"] = skipped_recent
        stats["items"] = _orphan_items(orphans, item_limit)
        result[target] = stats
        result["scanned"] += stats["total"]
        result["deleted"] += deleted
        result["freed_bytes"] += freed
    return result


def gc_media_orphans(
    *, dry_run: bool = False, min_age_seconds: float = 60.0
) -> dict[str, int]:
    stats, orphans = _walk_orphans(_target_dir("orphans"), referenced_blob_names())
    stats["deleted"] = 0
    stats["freed_bytes"] = 0
    stats["skipped_recent"] = 0
    now = time.time()
    for path, size in orphans:
        if dry_run:
            print(f"[dry-run] 孤儿 blob: {path} ({size} B)")
            continue
        if min_age_seconds > 0:
            try:
                if now - path.stat().st_mtime < min_age_seconds:
                    stats["skipped_recent"] += 1
                    continue
            except OSError:
                continue
        try:
            path.unlink()
        except OSError as exc:
            print(f"删除失败 {path}: {exc}", file=sys.stderr)
            continue
        stats["deleted"] += 1
        stats["freed_bytes"] += size
    return stats
