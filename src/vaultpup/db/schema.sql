-- VaultPup SQLite 参考 DDL（与 ORM 模型对齐；运行时以 Alembic/ORM 为准）
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL CHECK (kind = 'bot'),
    telegram_id   INTEGER,
    username      TEXT,
    display_name  TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, telegram_id)
);

CREATE TABLE IF NOT EXISTS chats (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id  INTEGER NOT NULL,
    type        TEXT NOT NULL,
    title       TEXT,
    username    TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (account_id, tg_chat_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id          INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id          INTEGER NOT NULL,
    tg_message_id       INTEGER,
    source              TEXT NOT NULL,
    sender_id           INTEGER,
    sender_name         TEXT,
    forward_kind        TEXT NOT NULL DEFAULT 'none',
    forward_id          INTEGER,
    forward_name        TEXT,
    forward_message_id  INTEGER,
    message_link        TEXT,
    content_type        TEXT NOT NULL,
    text                TEXT,
    caption             TEXT,
    entities_json       TEXT,
    caption_entities_json TEXT,
    media_group_id      TEXT,
    reply_to_message_id INTEGER,
    quote_text          TEXT,
    message_thread_id   INTEGER,
    is_topic_message    INTEGER NOT NULL DEFAULT 0,
    date                TEXT NOT NULL,
    edit_date           TEXT,
    is_deleted          INTEGER NOT NULL DEFAULT 0,
    deleted_at          TEXT,
    local_edited_at     TEXT,
    local_edited_by     TEXT,
    original_text       TEXT,
    original_caption    TEXT,
    original_entities_json TEXT,
    original_caption_entities_json TEXT,
    raw_json            TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (account_id, tg_chat_id, tg_message_id)
);

CREATE TABLE IF NOT EXISTS media (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id               INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind                     TEXT NOT NULL,
    telegram_file_id         TEXT,
    telegram_thumb_file_id   TEXT,
    telegram_file_unique_id  TEXT,
    file_name                TEXT,
    mime                     TEXT,
    size_bytes               INTEGER,
    width                    INTEGER,
    height                   INTEGER,
    duration                 INTEGER,
    sticker_format           TEXT,
    sticker_emoji            TEXT,
    has_spoiler              INTEGER NOT NULL DEFAULT 0,
    sha256                   TEXT,
    blob_path                TEXT,
    thumb_path               TEXT,
    status                   TEXT NOT NULL DEFAULT 'pending',
    error                    TEXT,
    created_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS ix_media_file_unique ON media(telegram_file_unique_id)
    WHERE telegram_file_unique_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_media_sha ON media(sha256) WHERE sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_media_message ON media(message_id);
CREATE INDEX IF NOT EXISTS ix_media_status ON media(status);
CREATE INDEX IF NOT EXISTS ix_messages_chat_date ON messages(account_id, tg_chat_id, date);
CREATE INDEX IF NOT EXISTS ix_messages_media_group ON messages(account_id, tg_chat_id, media_group_id);
CREATE INDEX IF NOT EXISTS ix_messages_date ON messages(date);

CREATE TABLE IF NOT EXISTS custom_emojis (
    custom_emoji_id TEXT PRIMARY KEY,
    blob_path       TEXT,
    thumb_path      TEXT,
    mime            TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    error           TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_custom_emojis_status ON custom_emojis(status);

CREATE TABLE IF NOT EXISTS avatars (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL,
    tg_id          INTEGER NOT NULL,
    file_unique_id TEXT,
    blob_path      TEXT,
    thumb_path     TEXT,
    mime           TEXT,
    size           INTEGER,
    fetched_at     TEXT,
    expires_at     TEXT,
    status         TEXT NOT NULL DEFAULT 'pending',
    error          TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, tg_id)
);
CREATE INDEX IF NOT EXISTS ix_avatars_status ON avatars(status);
CREATE INDEX IF NOT EXISTS ix_avatars_expires ON avatars(expires_at);

CREATE TABLE IF NOT EXISTS tags (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name   TEXT NOT NULL UNIQUE,
    color  TEXT
);
CREATE TABLE IF NOT EXISTS message_tags (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, tag_id)
);
CREATE TABLE IF NOT EXISTS folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    parent_id  INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS message_folders (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    folder_id  INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, folder_id)
);
CREATE TABLE IF NOT EXISTS favorites (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS notes (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    body       TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    remind_at  TEXT NOT NULL,
    sent_at    TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_reminders_sent_remind ON reminders(sent_at, remind_at);

CREATE TABLE IF NOT EXISTS message_revisions (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id             INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    text                   TEXT,
    caption                TEXT,
    entities_json          TEXT,
    caption_entities_json  TEXT,
    quote_text             TEXT,
    edit_date              TEXT,
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_message_revisions_message ON message_revisions(message_id);

CREATE TABLE IF NOT EXISTS jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    type         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    priority     INTEGER NOT NULL DEFAULT 100,
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_run_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    started_at   TEXT,
    locked_by    TEXT,
    locked_until TEXT,
    dedup_key    TEXT,
    last_error   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_jobs_status_next_run ON jobs(status, next_run_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_jobs_dedup ON jobs(dedup_key) WHERE dedup_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS sync_state (
    account_id      INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id      INTEGER NOT NULL,
    last_message_id INTEGER,
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (account_id, tg_chat_id)
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL UNIQUE,
    query        TEXT NOT NULL,
    filters_json TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS share_links (
    token          TEXT PRIMARY KEY,
    scope_type     TEXT NOT NULL,
    scope_id       INTEGER NOT NULL,
    expires_at     TEXT,
    password_hash  TEXT,
    view_count     INTEGER NOT NULL DEFAULT 0,
    last_viewed_at TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT,
    password_hash TEXT NOT NULL,
    avatar_path TEXT,
    avatar_version INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 0,
    is_admin INTEGER NOT NULL DEFAULT 1,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS secrets (
    key        TEXT PRIMARY KEY,
    ciphertext BLOB NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS app_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS access_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    tg_id      INTEGER,
    username   TEXT,
    action     TEXT NOT NULL,
    scope      TEXT NOT NULL DEFAULT 'ingest',
    title      TEXT,
    note       TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, tg_id, scope)
);
CREATE INDEX IF NOT EXISTS ix_access_rules_lookup ON access_rules(kind, tg_id, action, scope);

CREATE TABLE IF NOT EXISTS pending_requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    kind              TEXT NOT NULL,
    tg_id             INTEGER,
    username          TEXT,
    title             TEXT,
    sample_message_id INTEGER,
    first_seen        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    last_seen         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    status            TEXT NOT NULL DEFAULT 'pending',
    handled_by        INTEGER,
    handled_at        TEXT
);
CREATE INDEX IF NOT EXISTS ix_pending_status ON pending_requests(status, last_seen DESC);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT,
    action     TEXT NOT NULL,
    target     TEXT,
    detail     TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS security_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_key   TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL,
    tg_user_id    INTEGER,
    tg_chat_id    INTEGER,
    username      TEXT,
    display_name  TEXT,
    event_type    TEXT NOT NULL DEFAULT 'message',
    event_types   TEXT,
    command_name  TEXT,
    content_type  TEXT,
    media_count   INTEGER NOT NULL DEFAULT 0,
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    text_length   INTEGER NOT NULL DEFAULT 0,
    content_hash  TEXT,
    risk_flags    TEXT,
    status        TEXT NOT NULL DEFAULT 'observed',
    count         INTEGER NOT NULL DEFAULT 1,
    first_seen    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    last_seen     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_security_events_status ON security_events(status, last_seen);
CREATE INDEX IF NOT EXISTS ix_security_events_kind ON security_events(kind, tg_user_id);
