"""数据库迁移封装。生产用 Alembic；无迁移脚本时以 create_all 兜底（仅开发）。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, inspect, text

from vaultpup.db.models import Base
from vaultpup.db.session import get_engine
from vaultpup.logging import get_logger

log = get_logger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_INI = _REPO_ROOT / "alembic.ini" if (_REPO_ROOT / "alembic.ini").exists() else Path("alembic.ini")

# 旧库补列定义：仅登记 create_all 无法补上的新增列，按 SQLite 渲染 SQL。
_COLUMN_UPGRADES: dict[str, dict[str, dict]] = {
    "messages": {
        "caption_entities_json": {"type": "json"},
        "media_group_id": {"type": "string", "length": 64},
        "reply_to_message_id": {"type": "bigint"},
        "quote_text": {"type": "text"},
        "message_thread_id": {"type": "bigint"},
        "is_topic_message": {"type": "boolean"},
        "deleted_at": {"type": "text"},
        "local_edited_at": {"type": "text"},
        "local_edited_by": {"type": "string", "length": 255},
        "original_text": {"type": "text"},
        "original_caption": {"type": "text"},
        "original_entities_json": {"type": "json"},
        "original_caption_entities_json": {"type": "json"},
    },
    "jobs": {
        "started_at": {"type": "text"},
    },
    "media": {
        "has_spoiler": {"type": "boolean"},
        "telegram_thumb_file_id": {"type": "text"},
    },
    "custom_emojis": {
        "blob_path": {"type": "text"},
        "thumb_path": {"type": "text"},
        "mime": {"type": "string", "length": 255},
        "status": {"type": "string", "length": 16},
        "error": {"type": "text"},
        "created_at": {"type": "text"},
    },
    "share_links": {
        "password_hash": {"type": "text"},
        "view_count": {"type": "integer"},
        "last_viewed_at": {"type": "text"},
    },
    "local_thread_messages": {
        "origin": {
            "type": "string",
            "length": 16,
            "not_null": True,
            "default": "'local'",
        },
        "collection_token": {"type": "string", "length": 64},
        "is_deleted": {"type": "boolean"},
        "deleted_at": {"type": "text"},
    },
    "local_threads": {
        "is_deleted": {"type": "boolean"},
        "deleted_at": {"type": "text"},
    },
    "local_replies": {
        "is_deleted": {"type": "boolean"},
        "deleted_at": {"type": "text"},
    },
}

_MEDIA_GROUP_INDEX = (
    "ix_messages_media_group",
    "messages",
    "account_id, tg_chat_id, media_group_id",
)


def _column_type_sql(spec: dict) -> str:
    """把列定义渲染为 SQLite 的宽松类型。"""
    kind = spec["type"]
    if kind == "json":
        return "TEXT"
    if kind == "integer":
        return "INTEGER NOT NULL DEFAULT 0"
    if kind == "bigint":
        return "INTEGER"
    if kind == "text":
        return "TEXT"
    if kind == "string":
        default = f" DEFAULT {spec['default']}" if spec.get("default") else ""
        not_null = " NOT NULL" if spec.get("not_null") else ""
        return f"VARCHAR({spec['length']}){default}{not_null}"
    if kind == "boolean":
        return "INTEGER NOT NULL DEFAULT 0"
    raise ValueError(f"unsupported column type: {kind}")


def _ensure_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    preparer = engine.dialect.identifier_preparer

    for table, columns in _COLUMN_UPGRADES.items():
        if table not in table_names:
            continue
        existing = {col["name"] for col in inspector.get_columns(table)}
        for name, spec in columns.items():
            if name in existing:
                continue
            ddl = (
                f"ALTER TABLE {preparer.quote(table)} "
                f"ADD COLUMN {preparer.quote(name)} {_column_type_sql(spec)}"
            )
            with engine.begin() as conn:
                conn.execute(text(ddl))
            log.info("schema_add_column", table=table, column=name)


def _ensure_indexes(engine: Engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    preparer = engine.dialect.identifier_preparer
    existing = {table: {idx["name"] for idx in inspector.get_indexes(table)} for table in tables}
    # 兼容旧库：媒体组索引保持历史名称；其余使用模型声明的全部索引。
    model_indexes: list[tuple[str, str, tuple[str, ...]]] = [
        (_MEDIA_GROUP_INDEX[0], _MEDIA_GROUP_INDEX[1], tuple(
            col.strip() for col in _MEDIA_GROUP_INDEX[2].split(",")
        ))
    ]
    for table_name, model_table in Base.metadata.tables.items():
        for index in model_table.indexes:
            columns = tuple(column.name for column in index.columns)
            if index.name:
                model_indexes.append((str(index.name), table_name, columns))
    for index_name, table_name, columns in model_indexes:
        if table_name not in tables or index_name in existing.get(table_name, set()):
            continue
        quoted_columns = ", ".join(preparer.quote(col) for col in columns)
        ddl = (
            f"CREATE INDEX IF NOT EXISTS {preparer.quote(index_name)} "
            f"ON {preparer.quote(table_name)} ({quoted_columns})"
        )
        with engine.begin() as conn:
            conn.execute(text(ddl))
        existing.setdefault(table_name, set()).add(index_name)
        log.info("schema_add_index", index=index_name)


def _ensure_schema(engine: Engine) -> None:
    _ensure_columns(engine)
    _ensure_indexes(engine)


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    script_dir = ALEMBIC_INI.parent / "alembic"
    if script_dir.is_dir():
        cfg.set_main_option("script_location", str(script_dir))
    return cfg


def _existing_tables(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def _upgrade_with_alembic(engine: Engine) -> None:
    """按库现状选择升级路径，兼容全新库、无版本的旧库与已纳管库。"""
    from alembic import command
    from vaultpup.db import search

    cfg = _alembic_config()
    tables = _existing_tables(engine)
    has_version = "alembic_version" in tables

    if not tables:
        # 全新空库：直接跑初始迁移建表。
        log.info("alembic_upgrade_fresh")
        command.upgrade(cfg, "head")
    elif not has_version:
        # 旧库（create_all 时代，无 alembic_version）：
        # 先补齐 ORM 表与已知补列/索引，再 stamp 到 head 表示已对齐。
        log.info("alembic_stamp_legacy", tables=len(tables))
        Base.metadata.create_all(engine)
        _ensure_schema(engine)
        command.stamp(cfg, "head")
    else:
        # 已纳管库：正常按版本升级，并幂等补列以防人工改动。
        log.info("alembic_upgrade_existing")
        command.upgrade(cfg, "head")
        _ensure_schema(engine)

    # FTS 由 ensure_index 统一管理（幂等，避免重复创建）。
    search.ensure_index(engine)
    log.info(
        "alembic_upgrade_done",
        fresh=not tables,
        legacy=bool(tables) and not has_version,
    )


def upgrade() -> None:
    from vaultpup.db import search

    engine = get_engine()
    if not ALEMBIC_INI.exists():
        log.warning("alembic_missing_using_create_all")
        Base.metadata.create_all(engine)
        _ensure_schema(engine)
        search.ensure_index(engine)
        return

    try:
        _upgrade_with_alembic(engine)
    except Exception:
        log.exception(
            "alembic_upgrade_failed",
            dialect=engine.dialect.name,
            ini=str(ALEMBIC_INI),
        )
        raise
