"""旧库升级：create_all 后幂等补列/补索引，且保留旧数据。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from vaultpup.db import migrate

_NEW_MESSAGE_COLUMNS = {
    "caption_entities_json",
    "media_group_id",
    "reply_to_message_id",
    "quote_text",
    "message_thread_id",
    "is_topic_message",
}

_LEGACY_DDL = """
CREATE TABLE accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    telegram_id INTEGER,
    username TEXT,
    display_name TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, telegram_id)
);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id INTEGER NOT NULL,
    tg_message_id INTEGER,
    source TEXT NOT NULL,
    sender_id INTEGER,
    sender_name TEXT,
    forward_kind TEXT NOT NULL DEFAULT 'none',
    forward_id INTEGER,
    forward_name TEXT,
    forward_message_id INTEGER,
    message_link TEXT,
    content_type TEXT NOT NULL,
    text TEXT,
    caption TEXT,
    entities_json TEXT,
    date TEXT NOT NULL,
    edit_date TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    raw_json TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (account_id, tg_chat_id, tg_message_id)
);

CREATE TABLE media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    telegram_file_id TEXT,
    telegram_file_unique_id TEXT,
    file_name TEXT,
    mime TEXT,
    size_bytes INTEGER,
    width INTEGER,
    height INTEGER,
    duration INTEGER,
    sticker_format TEXT,
    sticker_emoji TEXT,
    sha256 TEXT,
    blob_path TEXT,
    thumb_path TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    priority INTEGER NOT NULL DEFAULT 100,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_run_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    locked_by TEXT,
    locked_until TEXT,
    dedup_key TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

INSERT INTO accounts (id, kind, telegram_id, username, display_name)
VALUES (1, 'bot', 100, 'legacy_bot', 'Legacy Bot');

INSERT INTO messages (id, account_id, tg_chat_id, tg_message_id, source, content_type, text, date)
VALUES (1, 1, -100, 42, 'bot', 'text', 'legacy hello', '2024-01-01T00:00:00Z');

INSERT INTO media (id, message_id, kind, telegram_file_id, status)
VALUES (1, 1, 'photo', 'file-1', 'done');
"""


def _reset_db(monkeypatch, data_dir: Path) -> Path:
    monkeypatch.setenv("VAULTPUP_DATA_DIR", str(data_dir))

    from vaultpup.config import get_settings
    from vaultpup.db import session as session_mod
    from vaultpup.settings import service as service_mod

    get_settings.cache_clear()
    service_mod.get_settings_service.cache_clear()
    if session_mod._engine is not None:
        session_mod._engine.dispose()
    session_mod._engine = None
    session_mod._SessionLocal = None

    db_path = data_dir / "db" / "vaultpup.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def _table_columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row[1] for row in rows}


def _index_names(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(f"PRAGMA index_list({table})").fetchall()
    return {row[1] for row in rows}


def test_upgrade_adds_missing_columns_and_keeps_legacy_data(tmp_path, monkeypatch):
    data_dir = tmp_path / "legacy"
    db_path = _reset_db(monkeypatch, data_dir)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(_LEGACY_DDL)

    assert not (_NEW_MESSAGE_COLUMNS & _table_columns(db_path, "messages"))
    assert "has_spoiler" not in _table_columns(db_path, "media")
    assert "started_at" not in _table_columns(db_path, "jobs")
    assert "ix_messages_media_group" not in _index_names(db_path, "messages")

    migrate.upgrade()

    assert _NEW_MESSAGE_COLUMNS <= _table_columns(db_path, "messages")
    assert "has_spoiler" in _table_columns(db_path, "media")
    assert "started_at" in _table_columns(db_path, "jobs")
    assert "ix_messages_media_group" in _index_names(db_path, "messages")

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT text, is_topic_message FROM messages WHERE id = 1"
        ).fetchone()
        media = conn.execute(
            "SELECT telegram_file_id, has_spoiler FROM media WHERE id = 1"
        ).fetchone()
    assert row == ("legacy hello", 0)
    assert media == ("file-1", 0)


def test_upgrade_is_idempotent(tmp_path, monkeypatch):
    data_dir = tmp_path / "legacy_twice"
    db_path = _reset_db(monkeypatch, data_dir)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(_LEGACY_DDL)

    migrate.upgrade()
    migrate.upgrade()

    assert _NEW_MESSAGE_COLUMNS <= _table_columns(db_path, "messages")
    assert "has_spoiler" in _table_columns(db_path, "media")
    assert "started_at" in _table_columns(db_path, "jobs")
    assert "ix_messages_media_group" in _index_names(db_path, "messages")
    with sqlite3.connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    assert count == 1


def test_upgrade_on_fresh_database(tmp_path, monkeypatch):
    data_dir = tmp_path / "fresh"
    db_path = _reset_db(monkeypatch, data_dir)

    migrate.upgrade()
    migrate.upgrade()

    assert _NEW_MESSAGE_COLUMNS <= _table_columns(db_path, "messages")
    assert "has_spoiler" in _table_columns(db_path, "media")
    assert "ix_messages_media_group" in _index_names(db_path, "messages")
    with sqlite3.connect(db_path) as conn:
        table_names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"accounts", "messages", "media"} <= table_names
