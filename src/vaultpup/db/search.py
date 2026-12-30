"""全文检索：SQLite FTS5(trigram) 优先，不可用时回退 LIKE。

FTS 使用 external content 表（rowid = messages.id），由触发器保持增删改同步；
`ensure_index` 在首次创建索引时回填既有行。SQLite 不支持 FTS5/trigram 时自动走
可参数化、可转义的 LIKE 回退路径。
"""

from __future__ import annotations

import weakref
from datetime import datetime, timezone

from sqlalchemy import Engine, exists, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from vaultpup.db.models import Media, Message, MessageFolder, MessageTag
from vaultpup.db.session import get_engine, session_scope
from vaultpup.logging import get_logger

log = get_logger(__name__)

_FTS_TABLE = "messages_fts"
_LOCAL_FTS_TABLE = "local_thread_messages_fts"
_MIN_TRIGRAM_CHARS = 3
_ESCAPE = "\\"
_TRIGGER_NAMES = ("messages_fts_ai", "messages_fts_ad", "messages_fts_au")
_LOCAL_TRIGGER_NAMES = (
    "local_thread_messages_fts_ai",
    "local_thread_messages_fts_ad",
    "local_thread_messages_fts_au",
)

_support_cache: "weakref.WeakKeyDictionary[Engine, bool]" = weakref.WeakKeyDictionary()

_CREATE_FTS = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {_FTS_TABLE} USING fts5(
    text,
    caption,
    content='messages',
    content_rowid='id',
    tokenize='trigram'
)
"""

_CREATE_TRIGGERS = (
    f"""
    CREATE TRIGGER IF NOT EXISTS messages_fts_ai AFTER INSERT ON messages BEGIN
        INSERT INTO {_FTS_TABLE}(rowid, text, caption)
        VALUES (new.id, new.text, new.caption);
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS messages_fts_ad AFTER DELETE ON messages BEGIN
        INSERT INTO {_FTS_TABLE}({_FTS_TABLE}, rowid, text, caption)
        VALUES ('delete', old.id, old.text, old.caption);
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS messages_fts_au AFTER UPDATE ON messages BEGIN
        INSERT INTO {_FTS_TABLE}({_FTS_TABLE}, rowid, text, caption)
        VALUES ('delete', old.id, old.text, old.caption);
        INSERT INTO {_FTS_TABLE}(rowid, text, caption)
        VALUES (new.id, new.text, new.caption);
    END
    """,
)


_CREATE_LOCAL_FTS = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS {_LOCAL_FTS_TABLE} USING fts5(
    text,
    content='local_thread_messages',
    content_rowid='id',
    tokenize='trigram'
)
"""

_CREATE_LOCAL_TRIGGERS = (
    f"""
    CREATE TRIGGER IF NOT EXISTS local_thread_messages_fts_ai AFTER INSERT ON local_thread_messages BEGIN
        INSERT INTO {_LOCAL_FTS_TABLE}(rowid, text)
        VALUES (new.id, new.text);
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS local_thread_messages_fts_ad AFTER DELETE ON local_thread_messages BEGIN
        INSERT INTO {_LOCAL_FTS_TABLE}({_LOCAL_FTS_TABLE}, rowid, text)
        VALUES ('delete', old.id, old.text);
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS local_thread_messages_fts_au AFTER UPDATE ON local_thread_messages BEGIN
        INSERT INTO {_LOCAL_FTS_TABLE}({_LOCAL_FTS_TABLE}, rowid, text)
        VALUES ('delete', old.id, old.text);
        INSERT INTO {_LOCAL_FTS_TABLE}(rowid, text)
        VALUES (new.id, new.text);
    END
    """,
)


def _detect_fts5_trigram(engine: Engine) -> bool:
    """通过临时表试探当前 SQLite 是否启用 FTS5 且支持 trigram 分词。"""
    if engine.dialect.name != "sqlite":
        return False
    cached = _support_cache.get(engine)
    if cached is not None:
        return cached

    supported = False
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS temp._vaultpup_fts_probe"))
            conn.execute(
                text(
                    "CREATE VIRTUAL TABLE temp._vaultpup_fts_probe "
                    "USING fts5(x, tokenize='trigram')"
                )
            )
            conn.execute(text("DROP TABLE temp._vaultpup_fts_probe"))
        supported = True
    except Exception as exc:  # noqa: BLE001 - 探测失败即走回退
        log.warning("search_fts5_trigram_unavailable", error=str(exc))
    _support_cache[engine] = supported
    return supported


def _table_exists(engine: Engine, name: str) -> bool:
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :name"),
            {"name": name},
        ).first()
    return row is not None


def _trigger_names(engine: Engine, table: str = "messages") -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = :table"),
            {"table": table},
        ).all()
    return {str(row[0]) for row in rows}


def ensure_index(engine: Engine) -> bool:
    """确保 FTS 表/触发器存在并回填既有消息；返回是否启用 FTS。"""
    if not _detect_fts5_trigram(engine):
        log.warning("search_using_like_fallback", dialect=engine.dialect.name)
        return False
    if not _table_exists(engine, "messages"):
        log.warning("search_messages_table_missing")
        return False

    table_existed = _table_exists(engine, _FTS_TABLE)
    triggers_exist = set(_TRIGGER_NAMES) <= _trigger_names(engine)
    needs_backfill = not table_existed or not triggers_exist

    with engine.begin() as conn:
        conn.execute(text(_CREATE_FTS))
        for statement in _CREATE_TRIGGERS:
            conn.execute(text(statement))
        if needs_backfill:
            conn.execute(text(f"INSERT INTO {_FTS_TABLE}({_FTS_TABLE}) VALUES('rebuild')"))

    if _table_exists(engine, "local_thread_messages"):
        local_existed = _table_exists(engine, _LOCAL_FTS_TABLE)
        local_triggers = set(_LOCAL_TRIGGER_NAMES) <= _trigger_names(engine, "local_thread_messages")
        local_backfill = not local_existed or not local_triggers
        with engine.begin() as conn:
            conn.execute(text(_CREATE_LOCAL_FTS))
            for statement in _CREATE_LOCAL_TRIGGERS:
                conn.execute(text(statement))
            if local_backfill:
                conn.execute(text(f"INSERT INTO {_LOCAL_FTS_TABLE}({_LOCAL_FTS_TABLE}) VALUES('rebuild')"))

    log.info(
        "search_index_ready",
        backend="fts5",
        created=not table_existed,
        backfilled=needs_backfill,
    )
    return True


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _escape_like(value: str) -> str:
    return (
        value.replace(_ESCAPE, _ESCAPE * 2)
        .replace("%", _ESCAPE + "%")
        .replace("_", _ESCAPE + "_")
    )


def _search_fts(
    engine: Engine,
    query: str,
    limit: int,
    offset: int = 0,
    content_type: str | None = None,
    chat_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sender: str | None = None,
    tag_id: int | None = None,
    folder_id: int | None = None,
    has_media: bool | None = None,
) -> list[int] | None:
    phrase = '"' + query.replace('"', '""') + '"'
    clauses = [f"{_FTS_TABLE} MATCH :match", "m.is_deleted = 0"]
    params: dict[str, object] = {"match": phrase, "limit": limit, "offset": offset}
    if content_type is not None:
        clauses.append("m.content_type = :content_type")
        params["content_type"] = content_type
    if chat_id is not None:
        clauses.append("m.tg_chat_id = :chat_id")
        params["chat_id"] = chat_id
    if date_from is not None:
        clauses.append("m.date >= :date_from")
        params["date_from"] = _utc_naive(date_from).isoformat(
            sep=" ", timespec="microseconds"
        )
    if date_to is not None:
        clauses.append("m.date <= :date_to")
        params["date_to"] = _utc_naive(date_to).isoformat(
            sep=" ", timespec="microseconds"
        )
    if sender:
        clauses.append("m.sender_name LIKE :sender ESCAPE '\\'")
        params["sender"] = f"%{_escape_like(sender)}%"
    if tag_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM message_tags mt WHERE mt.message_id = m.id AND mt.tag_id = :tag_id)"
        )
        params["tag_id"] = tag_id
    if folder_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM message_folders mf WHERE mf.message_id = m.id AND mf.folder_id = :folder_id)"
        )
        params["folder_id"] = folder_id
    if has_media is True:
        clauses.append("EXISTS (SELECT 1 FROM media md WHERE md.message_id = m.id)")
    elif has_media is False:
        clauses.append("NOT EXISTS (SELECT 1 FROM media md WHERE md.message_id = m.id)")
    stmt = text(
        f"SELECT m.id FROM {_FTS_TABLE} "
        f"JOIN messages m ON m.id = {_FTS_TABLE}.rowid "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY m.date DESC, m.id DESC LIMIT :limit OFFSET :offset"
    )
    try:
        with engine.connect() as conn:
            rows = conn.execute(stmt, params).all()
        return [int(row[0]) for row in rows]
    except SQLAlchemyError as exc:
        log.warning("search_fts_query_failed", error=str(exc))
        return None


def _search_like(
    engine: Engine,
    query: str,
    limit: int,
    offset: int = 0,
    content_type: str | None = None,
    chat_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sender: str | None = None,
    tag_id: int | None = None,
    folder_id: int | None = None,
    has_media: bool | None = None,
) -> list[int]:
    pattern = f"%{_escape_like(query)}%"
    with session_scope() as db:
        conditions = [
            Message.text.like(pattern, escape=_ESCAPE),
            Message.caption.like(pattern, escape=_ESCAPE),
        ]
        filters = [or_(*conditions), Message.is_deleted.is_(False)]
        if content_type is not None:
            filters.append(Message.content_type == content_type)
        if chat_id is not None:
            filters.append(Message.tg_chat_id == chat_id)
        if date_from is not None:
            filters.append(Message.date >= _utc_naive(date_from))
        if date_to is not None:
            filters.append(Message.date <= _utc_naive(date_to))
        if sender:
            filters.append(Message.sender_name.like(f"%{_escape_like(sender)}%", escape=_ESCAPE))
        if tag_id is not None:
            filters.append(
                exists().where(
                    MessageTag.message_id == Message.id, MessageTag.tag_id == tag_id
                )
            )
        if folder_id is not None:
            filters.append(
                exists().where(
                    MessageFolder.message_id == Message.id,
                    MessageFolder.folder_id == folder_id,
                )
            )
        if has_media is True:
            filters.append(exists().where(Media.message_id == Message.id))
        elif has_media is False:
            filters.append(~exists().where(Media.message_id == Message.id))
        stmt = (
            select(Message.id)
            .where(*filters)
            .order_by(Message.date.desc(), Message.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [int(row) for row in db.scalars(stmt)]


def _should_use_fts(engine: Engine, query: str) -> bool:
    if len(query) < _MIN_TRIGRAM_CHARS:
        return False
    if not _detect_fts5_trigram(engine):
        return False
    return _table_exists(engine, _FTS_TABLE)


def search_messages(
    query: str,
    limit: int = 50,
    offset: int = 0,
    content_type: str | None = None,
    chat_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sender: str | None = None,
    tag_id: int | None = None,
    folder_id: int | None = None,
    has_media: bool | None = None,
) -> list[int]:
    """返回匹配的消息 id，按日期倒序；支持基础过滤条件。"""
    q = (query or "").strip()
    if not q or limit <= 0:
        return []
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))

    engine = get_engine()
    if _should_use_fts(engine, q):
        ids = _search_fts(
            engine,
            q,
            limit,
            offset,
            content_type,
            chat_id,
            date_from,
            date_to,
            sender,
            tag_id,
            folder_id,
            has_media,
        )
        if ids is not None:
            return ids
    else:
        log.debug("search_using_like_fallback", query_len=len(q), dialect=engine.dialect.name)
    return _search_like(
        engine,
        q,
        limit,
        offset,
        content_type,
        chat_id,
        date_from,
        date_to,
        sender,
        tag_id,
        folder_id,
        has_media,
    )


def _local_filter_clauses(
    *,
    content_type: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    sender: str | None,
    has_media: bool | None,
    include_local_origin: bool = False,
    params: dict[str, object],
) -> list[str]:
    clauses: list[str] = []
    if content_type is not None:
        if content_type == "text":
            clauses.extend(["m.text IS NOT NULL", "TRIM(m.text) != ''"])
        elif content_type == "photo":
            clauses.append(
                "EXISTS (SELECT 1 FROM local_thread_attachments a "
                "WHERE a.message_id = m.id AND a.mime LIKE 'image/%')"
            )
        elif content_type == "video":
            clauses.append(
                "EXISTS (SELECT 1 FROM local_thread_attachments a "
                "WHERE a.message_id = m.id AND a.mime LIKE 'video/%')"
            )
        elif content_type in ("audio", "voice"):
            clauses.append(
                "EXISTS (SELECT 1 FROM local_thread_attachments a "
                "WHERE a.message_id = m.id AND a.mime LIKE 'audio/%')"
            )
        elif content_type == "document":
            clauses.extend(
                [
                    "EXISTS (SELECT 1 FROM local_thread_attachments a "
                    "WHERE a.message_id = m.id)",
                    "NOT EXISTS (SELECT 1 FROM local_thread_attachments a "
                    "WHERE a.message_id = m.id AND (a.mime LIKE 'image/%' "
                    "OR a.mime LIKE 'video/%' OR a.mime LIKE 'audio/%'))",
                ]
            )
        else:
            clauses.append("1 = 0")
    if date_from is not None:
        clauses.append("m.created_at >= :date_from")
        params["date_from"] = _utc_naive(date_from).isoformat(
            sep=" ", timespec="microseconds"
        )
    if date_to is not None:
        clauses.append("m.created_at <= :date_to")
        params["date_to"] = _utc_naive(date_to).isoformat(
            sep=" ", timespec="microseconds"
        )
    if sender:
        params["sender"] = f"%{_escape_like(sender)}%"
        if include_local_origin:
            clauses.append(
                "(m.author LIKE :sender ESCAPE '\\' OR m.origin != 'collection')"
            )
        else:
            clauses.append("m.author LIKE :sender ESCAPE '\\'")
    if has_media is True:
        clauses.append(
            "EXISTS (SELECT 1 FROM local_thread_attachments a WHERE a.message_id = m.id)"
        )
    elif has_media is False:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM local_thread_attachments a WHERE a.message_id = m.id)"
        )
    return clauses


def search_local_message_ids(
    query: str,
    *,
    thread_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    content_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sender: str | None = None,
    has_media: bool | None = None,
    include_local_origin: bool = False,
) -> list[int]:
    """本地会话消息搜索：FTS5 trigram 优先，短词/无 FTS/纯筛选时回退 SQL。"""
    q = (query or "").strip()
    if limit <= 0:
        return []
    limit = max(1, min(int(limit), 5000))
    offset = max(0, int(offset))
    has_filters = any(
        value is not None
        for value in (content_type, date_from, date_to, sender, has_media)
    )
    if not q and not has_filters:
        return []
    engine = get_engine()
    base_clauses = ["m.is_deleted = 0", "t.is_deleted = 0"]
    base_params: dict[str, object] = {"limit": limit, "offset": offset}
    if thread_id is not None:
        base_clauses.append("m.thread_id = :thread_id")
        base_params["thread_id"] = thread_id
    base_clauses.extend(
        _local_filter_clauses(
            content_type=content_type,
            date_from=date_from,
            date_to=date_to,
            sender=sender,
            has_media=has_media,
            include_local_origin=include_local_origin,
            params=base_params,
        )
    )
    use_fts = (
        bool(q)
        and len(q) >= _MIN_TRIGRAM_CHARS
        and _detect_fts5_trigram(engine)
        and _table_exists(engine, _LOCAL_FTS_TABLE)
    )
    if use_fts:
        phrase = '"' + q.replace('"', '""') + '"'
        params = {
            **base_params,
            "match": phrase,
            "pattern": f"%{_escape_like(q)}%",
        }
        clauses = [
            (
                f"(m.id IN (SELECT rowid FROM {_LOCAL_FTS_TABLE} "
                f"WHERE {_LOCAL_FTS_TABLE} MATCH :match) "
                "OR EXISTS (SELECT 1 FROM local_thread_attachments a "
                "WHERE a.message_id = m.id AND a.file_name LIKE :pattern ESCAPE '\\'))"
            ),
            *base_clauses,
        ]
        stmt = text(
            "SELECT m.id FROM local_thread_messages m "
            "JOIN local_threads t ON t.id = m.thread_id "
            f"WHERE {' AND '.join(clauses)} "
            "ORDER BY m.updated_at DESC, m.id DESC LIMIT :limit OFFSET :offset"
        )
        try:
            with engine.connect() as conn:
                return [int(row[0]) for row in conn.execute(stmt, params).all()]
        except SQLAlchemyError as exc:
            log.warning("local_search_fts_query_failed", error=str(exc))
    clauses = list(base_clauses)
    params = dict(base_params)
    if q:
        clauses.append(
            "(m.text LIKE :pattern ESCAPE '\\' "
            "OR EXISTS (SELECT 1 FROM local_thread_attachments a "
            "WHERE a.message_id = m.id AND a.file_name LIKE :pattern ESCAPE '\\'))"
        )
        params["pattern"] = f"%{_escape_like(q)}%"
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT m.id FROM local_thread_messages m "
                "JOIN local_threads t ON t.id = m.thread_id "
                f"WHERE {' AND '.join(clauses)} "
                "ORDER BY m.updated_at DESC, m.id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        ).all()
        return [int(row[0]) for row in rows]
