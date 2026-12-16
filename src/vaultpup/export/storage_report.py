"""只读存储报告：重复媒体、孤儿 blob 与未引用缩略图。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from vaultpup.db.models import Media
from vaultpup.db.session import session_scope
from vaultpup.media.gc import scan_orphan_blobs, scan_orphan_thumbs

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _clamp_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_LIMIT
    return max(1, min(value, MAX_LIMIT))


def _duplicate_groups(column: Any, kind: str, limit: int) -> list[dict[str, Any]]:
    count = func.count(Media.id)
    size = func.max(Media.size_bytes)
    stmt = (
        select(
            column.label("key"),
            count.label("count"),
            size.label("size_bytes"),
        )
        .where(column.is_not(None))
        .group_by(column)
        .having(count > 1)
        .order_by(size.desc(), count.desc())
        .limit(limit)
    )
    with session_scope() as db:
        rows = db.execute(stmt).all()
    groups: list[dict[str, Any]] = []
    for key, total, unit_size in rows:
        if key is None:
            continue
        count_value = int(total)
        size_value = int(unit_size or 0)
        groups.append(
            {
                "type": kind,
                "key": str(key),
                "count": count_value,
                "size_bytes": size_value,
                "reclaimable_bytes": size_value * (count_value - 1),
            }
        )
    return groups


def build_storage_report(limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    capped = _clamp_limit(limit)
    duplicates = _duplicate_groups(Media.sha256, "sha256", capped)
    duplicates += _duplicate_groups(Media.telegram_file_unique_id, "unique_id", capped)
    duplicates.sort(
        key=lambda group: (
            -group["reclaimable_bytes"],
            -group["count"],
            group["type"],
            group["key"],
        )
    )
    return {
        "limit": capped,
        "duplicates": duplicates,
        "duplicate_group_count": len(duplicates),
        "duplicate_item_count": sum(group["count"] for group in duplicates),
        "duplicate_reclaimable_bytes": sum(
            group["reclaimable_bytes"] for group in duplicates
        ),
        "orphan_blobs": scan_orphan_blobs(limit=capped),
        "orphan_thumbs": scan_orphan_thumbs(limit=capped),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
