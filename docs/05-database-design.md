# 05 · 数据库设计

> **唯一数据库：SQLite（WAL）**；不再支持/不测试其它数据库。所有模型通过 SQLAlchemy 2.0 定义，迁移用 Alembic。
> 时间统一 **UTC、带时区**，SQLite 存 ISO8601 文本。

## 1. ER 概览

```
accounts 1─┬─< chats 1─< messages 1─< media
           └─< sync_state*             ├─< message_revisions
                                       ├─< message_tags >─ tags
                                       ├─< message_folders >─ folders
                                       ├─< favorites (1:1)
                                       ├─< notes (1:1)
                                       ├─< local_replies 1─< local_attachments
                                       └─< reminders

local_threads 1─< local_thread_messages 1─< local_thread_attachments
jobs (独立队列)      settings/secrets (KV)  app_state
share_links          access_rules          pending_requests       audit_log
avatars (kind,tg_id) custom_emojis         saved_searches
```

`* sync_state` 为 MTProto 遗留表，Bot-only 不再写入（保留以兼容旧库）；`message_revisions` 已实现。

说明：

- 单 Bot：`accounts` 仅保留一个 bot 身份行；支持在设置中更换凭据，不做多账号/多 Bot。
- `messages` 的幂等键：`(account_id, tg_chat_id, tg_message_id)`。
- `media` 的去重键：`telegram_file_unique_id`（可空，非贴纸可能无）与 `sha256`（下载后计算）。
- 物理文件只存一份于 `blobs/<sha256>`；`media` 行引用 blob。
- **整理表**：`tags` / `message_tags` / `folders` / `message_folders` / `favorites` / `notes` 已实现；
  `Tag/Folder/Favorite/Note` 及 `message_tags`/`message_folders` 关联模型与 API 已就绪；
  `message_revisions` 已实现（编辑历史）；`local_replies` / `local_attachments` 实现仅本地可见的回复与附件；`local_threads` / `local_thread_messages` / `local_thread_attachments` 实现纯本地会话。
  SQLite FTS5 虚拟表由启动时的 `db/search.py:ensure_index()` 按能力创建/回填。

## 2. 表结构（SQLite 参考 DDL）

```sql
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE accounts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind = 'bot'),
    telegram_id     INTEGER,
    username        TEXT,
    display_name    TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, telegram_id)
);

-- chats 由入库时 upsert（标题/用户名/类型）；列表按 messages 聚合，旧数据标题缺失回退 ID。
CREATE TABLE chats (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id      INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id      INTEGER NOT NULL,
    type            TEXT NOT NULL,        -- user/group/supergroup/channel
    title           TEXT,
    username        TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (account_id, tg_chat_id)
);

CREATE TABLE messages (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id            INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id            INTEGER NOT NULL,
    tg_message_id         INTEGER,
    source                TEXT NOT NULL,        -- 仅 forward（Bot 身份）
    sender_id             INTEGER,
    sender_name           TEXT,
    forward_kind          TEXT NOT NULL DEFAULT 'none',  -- user/hidden_user/chat/channel/none
    forward_id            INTEGER,
    forward_name          TEXT,
    forward_message_id    INTEGER,
    message_link          TEXT,
    content_type          TEXT NOT NULL,        -- text/photo/video/animation/document/audio/voice/sticker/video_note
    text                  TEXT,
    caption               TEXT,
    entities_json         TEXT,                 -- JSON: 正文实体
    caption_entities_json TEXT,                 -- JSON: 说明文字实体
    media_group_id        TEXT,                 -- 相册聚合组
    date                  TEXT NOT NULL,        -- UTC ISO8601
    edit_date             TEXT,
    is_deleted            INTEGER NOT NULL DEFAULT 0,  -- 仅本地/管理员操作
    reply_to_message_id   INTEGER,              -- 回复关系
    quote_text            TEXT,                 -- 引用文本
    message_thread_id     INTEGER,              -- 论坛主题/线程
    is_topic_message      INTEGER NOT NULL DEFAULT 0,
    raw_json              TEXT,                 -- 原始 payload（可裁剪）
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (account_id, tg_chat_id, tg_message_id)
);

-- 编辑历史（删除事件 Bot 收不到，故无“删除历史”）
CREATE TABLE message_revisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id      INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    text                   TEXT,
    caption                TEXT,
    entities_json          TEXT,
    caption_entities_json  TEXT,
    quote_text             TEXT,
    edit_date              TEXT,
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE media (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id              INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    kind                    TEXT NOT NULL,        -- photo/video/animation/document/audio/voice/sticker/video_note
    telegram_file_id        TEXT,
    telegram_file_unique_id TEXT,
    telegram_thumb_file_id  TEXT,                 -- Bot API thumbnail.file_id
    file_name               TEXT,
    mime                    TEXT,
    size_bytes              INTEGER,
    width                   INTEGER,
    height                  INTEGER,
    duration                INTEGER,
    sticker_format          TEXT,                 -- static/webm/tgs
    sticker_emoji           TEXT,
    has_spoiler             INTEGER NOT NULL DEFAULT 0, -- Telegram 防剧透媒体
    sha256                  TEXT,                 -- 下载后计算，去重键
    blob_path               TEXT,                 -- media/blobs/<sha256>
    thumb_path              TEXT,
    status                  TEXT NOT NULL DEFAULT 'pending', -- pending/downloading/ready/failed
    error                   TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE tags (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL UNIQUE,
    color   TEXT
);

CREATE TABLE message_tags (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, tag_id)
);

CREATE TABLE folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    parent_id  INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE message_folders (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    folder_id  INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, folder_id)
);

CREATE TABLE favorites (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE notes (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    body       TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE local_replies (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    author     TEXT,
    text       TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_local_replies_message ON local_replies(message_id, created_at);

CREATE TABLE local_attachments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    reply_id     INTEGER NOT NULL REFERENCES local_replies(id) ON DELETE CASCADE,
    file_name    TEXT,
    mime         TEXT,
    size_bytes   INTEGER,
    storage_path TEXT NOT NULL,
    thumb_path   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_local_attachments_reply ON local_attachments(reply_id);

CREATE TABLE local_threads (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE local_thread_messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id   INTEGER NOT NULL REFERENCES local_threads(id) ON DELETE CASCADE,
    reply_to_id INTEGER REFERENCES local_thread_messages(id) ON DELETE SET NULL,
    reply_snapshot TEXT,
    author      TEXT,
    origin      TEXT NOT NULL DEFAULT 'local',  -- local / collection
    collection_token TEXT,                      -- 收集来源链接（仅内部，不对外返回）
    text        TEXT,
    is_deleted  INTEGER NOT NULL DEFAULT 0,
    deleted_at  TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_local_thread_messages_thread ON local_thread_messages(thread_id, created_at);

CREATE TABLE local_thread_attachments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id   INTEGER NOT NULL REFERENCES local_thread_messages(id) ON DELETE CASCADE,
    file_name    TEXT,
    mime         TEXT,
    size_bytes   INTEGER,
    storage_path TEXT NOT NULL,
    thumb_path   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_local_thread_attachments_message ON local_thread_attachments(message_id);

CREATE TABLE jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    type         TEXT NOT NULL,          -- download/transcode/sync/export
    payload_json TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending', -- pending/running/done/failed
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

CREATE TABLE custom_emojis (
    custom_emoji_id TEXT PRIMARY KEY,
    blob_path       TEXT,
    thumb_path      TEXT,
    mime            TEXT,
    status          TEXT NOT NULL DEFAULT 'pending',
    error           TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_custom_emojis_status ON custom_emojis(status);

CREATE TABLE reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id  INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    remind_at   TEXT NOT NULL,
    sent_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_reminders_sent_remind ON reminders(sent_at, remind_at);

CREATE TABLE sync_state (
    account_id        INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    tg_chat_id        INTEGER NOT NULL,
    last_message_id   INTEGER,
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (account_id, tg_chat_id)
);

CREATE TABLE saved_searches (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL UNIQUE,
    query        TEXT NOT NULL,
    filters_json TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE share_links (
    token           TEXT PRIMARY KEY,
    scope_type      TEXT NOT NULL,          -- message/folder
    scope_id        INTEGER NOT NULL,
    expires_at      TEXT,
    password_hash   TEXT,
    view_count      INTEGER NOT NULL DEFAULT 0,
    last_viewed_at  TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE collection_links (
    token             TEXT PRIMARY KEY,
    thread_id         INTEGER NOT NULL REFERENCES local_threads(id) ON DELETE CASCADE,
    title             TEXT,
    hint              TEXT,
    password_hash     TEXT,
    expires_at        TEXT,
    enabled           INTEGER NOT NULL DEFAULT 1,
    allow_nickname    INTEGER NOT NULL DEFAULT 0,
    max_submissions   INTEGER,
    max_total_mb      INTEGER,
    submission_count  INTEGER NOT NULL DEFAULT 0,
    submitted_bytes   INTEGER NOT NULL DEFAULT 0,
    last_submitted_at TEXT,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_collection_links_thread ON collection_links(thread_id);

-- Web 登录用户（当前单管理员；保留 session_version 以支持会话失效）
CREATE TABLE users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE,
    display_name    TEXT,
    password_hash    TEXT NOT NULL,
    avatar_path     TEXT,
    avatar_version  INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 0,
    is_admin        INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 外观设置保存在 settings：appearance_wallpaper/accent/density/custom_blur/
-- custom_opacity/custom_dim/custom_fit/custom_url/wallpaper_version/configured
-- 上传的自定义壁纸存于 /data/profile/wallpapers/，不计入数据库 blob。

-- 机密配置（加密后存储；key 如 bot_token/api_hash/admin_password_hash）
CREATE TABLE secrets (
    key        TEXT PRIMARY KEY,
    ciphertext BLOB NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- 应用状态（引导是否完成、当前访问模式等）
CREATE TABLE app_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 访问白名单 / 拒绝规则
CREATE TABLE access_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,                 -- user/chat/channel/group
    tg_id      INTEGER,
    username   TEXT,
    action     TEXT NOT NULL,                 -- allow/deny
    scope      TEXT NOT NULL DEFAULT 'ingest',-- ingest/sync
    title      TEXT,
    note       TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE (kind, tg_id, scope)
);

-- 未知来源待审批
CREATE TABLE pending_requests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    kind              TEXT NOT NULL,
    tg_id             INTEGER,
    username          TEXT,
    title             TEXT,
    sample_message_id INTEGER,
    first_seen        TEXT NOT NULL,
    last_seen         TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending', -- pending/approved/denied
    handled_by        INTEGER,
    handled_at        TEXT
);

-- 管理操作审计
CREATE TABLE audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT,
    action     TEXT NOT NULL,
    target     TEXT,
    detail     TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE security_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_key   TEXT NOT NULL UNIQUE,     -- kind:id 或 kind:@username
    kind          TEXT NOT NULL,            -- user/group/channel
    tg_user_id    INTEGER,
    tg_chat_id    INTEGER,
    username      TEXT,
    display_name  TEXT,
    event_type    TEXT NOT NULL DEFAULT 'message',
    event_types   TEXT,                     -- 聚合出现过的类型
    command_name  TEXT,                     -- 仅命令名，不含参数
    content_type  TEXT,
    media_count   INTEGER NOT NULL DEFAULT 0,
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    text_length   INTEGER NOT NULL DEFAULT 0,
    content_hash  TEXT,                     -- 可选，仅哈希
    risk_flags    TEXT,
    status        TEXT NOT NULL DEFAULT 'observed',
    count         INTEGER NOT NULL DEFAULT 1,
    first_seen    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    last_seen     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
```

## 3. 索引

```sql
-- 注意：以下为普通索引（非唯一）。同一文件可被多条消息引用，
-- 物理副本在 blobs/<sha256> 共用，故 media 行允许重复的 file_unique_id / sha256。
CREATE INDEX ix_media_file_unique ON media(telegram_file_unique_id)
    WHERE telegram_file_unique_id IS NOT NULL;
CREATE INDEX ix_media_sha ON media(sha256) WHERE sha256 IS NOT NULL;
CREATE INDEX ix_media_message ON media(message_id);
CREATE INDEX ix_media_status ON media(status);
CREATE INDEX ix_messages_chat_date ON messages(account_id, tg_chat_id, date DESC);
CREATE INDEX ix_messages_date ON messages(date DESC);
CREATE INDEX ix_messages_type ON messages(content_type);
CREATE INDEX ix_messages_media_group ON messages(account_id, tg_chat_id, media_group_id);
CREATE INDEX ix_messages_thread ON messages(tg_chat_id, message_thread_id, date DESC); -- 计划
CREATE INDEX ix_message_revisions_message ON message_revisions(message_id);
CREATE INDEX ix_jobs_ready ON jobs(status, next_run_at);
CREATE INDEX ix_tags_name ON tags(name);
CREATE INDEX ix_access_rules_lookup ON access_rules(kind, tg_id, action, scope);
CREATE INDEX ix_pending_status ON pending_requests(status, last_seen DESC);
CREATE INDEX ix_audit_created ON audit_log(created_at DESC);
CREATE INDEX ix_security_events_status ON security_events(status, last_seen);
CREATE INDEX ix_security_events_kind ON security_events(kind, tg_user_id);

-- 队列可靠性（M1 加列）：可视化超时 + 去重 + 优先级
-- ALTER TABLE jobs ADD COLUMN priority INTEGER NOT NULL DEFAULT 100;
-- ALTER TABLE jobs ADD COLUMN locked_by TEXT;
-- ALTER TABLE jobs ADD COLUMN locked_until TEXT;
-- ALTER TABLE jobs ADD COLUMN dedup_key TEXT;
-- CREATE UNIQUE INDEX ux_jobs_dedup ON jobs(dedup_key) WHERE dedup_key IS NOT NULL;
```

## 4. 全文检索（SQLite FTS5）

> **当前实现**：SQLite 支持 FTS5+trigram 时创建 `messages_fts`（external content，`rowid=messages.id`，
> 列 `text/caption`），用 insert/update/delete 触发器同步并在首次建表时 `rebuild` 回填；
> 不支持 FTS5/trigram 时走参数化 `LIKE`。搜索 API 为 `GET /api/search?q=`。

### SQLite（FTS5）

```sql
-- 实际实现（db/search.py）：external content + 触发器同步
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    text, caption,
    content='messages', content_rowid='id',
    tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS messages_fts_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, text, caption) VALUES (new.id, new.text, new.caption);
END;
-- delete/update 触发器同理；首次建表执行 INSERT INTO messages_fts(messages_fts) VALUES('rebuild');
```

> **中文策略**：`trigram` 支持中文子串匹配、无需外部分词服务；查询短于 3 字符走 `LIKE`。
> 不支持 FTS5/trigram 时同样回退参数化 `LIKE`。当前 `db/search.py` 是函数模块，
> 未单独实现下方 `Protocol`；`Protocol` 仅作为未来多后端抽象草案。

未来多后端抽象草案（**未落地**；当前以 `db/search.py` 函数实现）：

```python
class SearchBackend(Protocol):
    def index(self, msg_id: int, fields: dict) -> None: ...
    def remove(self, msg_id: int) -> None: ...
    def query(self, q: str, limit: int, offset: int) -> list[int]: ...
```

> `messages` 的上下文/相册字段已进入 ORM 与 `create_all`；`message_revisions` 与热查询索引已纳入 Alembic 迁移。相关排期见 `docs/09` 与 `docs/12`。

## 5. SQLite 约定

| 主题 | 规则 |
|---|---|
| 类型 | 只用 SQLAlchemy 通用类型：`BigInteger`、`Text`、`JSON`、`Boolean`、`DateTime(timezone=True)` |
| 自增 | 用 `BigInteger + autoincrement`（SQLite rowid） |
| JSON | 用 `JSON` 类型（SQLite→TEXT）；不要依赖数据库专有 JSON 操作符 |
| 时间 | 统一 UTC；不要用数据库本地时区函数 |
| 布尔 | 用 `Boolean`，勿用 0/1 比较原生 SQL |
| 大小写/排序 | 不依赖 SQLite 默认排序；需要时显式 collation |
| FTS | 只经 `db/search.py`，禁止把 FTS SQL 散落到业务层 |
| upsert | 用 SQLAlchemy `insert().on_conflict_*`，或先查后写（单写队列下安全） |
| 迁移 | Alembic，人工审阅生成的迁移 |
| 队列认领 | SQLite `BEGIN IMMEDIATE`，`locked_until` 超时回收 |
| 机密 | `secrets.ciphertext` 用 Fernet（`/data/encryption.key`）加密；不写日志 |

## 6. 迁移与初始化

- 已提供 Alembic `0001_initial`（全部 ORM 表/索引；不含 FTS5，FTS 由 `db/search.ensure_index` 建）与
  `0002_media_thumb`、`0003_custom_emojis`、`0004_push_subscriptions`（历史遗留，已由 `0007_drop_web_push` 删除）、`0005_share_password_stats`、`0006_message_revisions`、`0007_drop_web_push`、`0008_saved_searches`、`0009_soft_delete`、`0010_cached_avatars`、`0011`–`0017`（本地编辑/回复/会话/缩略图）、`0018_user_profiles`、`0019_hot_query_indexes`、`0020_conversation_prefs`、`0021_collection_links`、`0022_local_message_origin`、`0023_local_trash`、`0024_local_trash_indexes`。
- `vaultpup db upgrade` 启动桥接（幂等）：
  - 空库 → `alembic upgrade head`；
  - 旧库（有表、无 `alembic_version`）→ `create_all + 补列/索引` → `alembic stamp head`；
  - 已有版本 → `alembic upgrade head` + 幂等补列；
  - 各路径最后执行 `search.ensure_index`。
- 无 `alembic.ini`（如旧镜像）时回退 `create_all + 补列/索引`。
- 幂等补列覆盖 `messages` 上下文/相册列与 `media.has_spoiler`；`_ensure_indexes` 会补齐模型声明的全部索引（含 `ix_messages_chat_date`、`ix_media_message`、`ix_jobs_status_next_run`、`ix_access_rules_lookup` 等）。
- `schema.sql` 仅作 SQLite 参考/自检。
- `0018_user_profiles` 新建 `users` 表；启动时如旧库仍只有 `secrets.admin_*`，会幂等迁移为首个管理员用户。
- `0019_hot_query_indexes` 为消息/媒体/任务/访问规则补充热查询索引。

## 7. 备份策略

- SQLite：`VACUUM INTO '/data/backups/vaultpup-YYYYMMDD.db'`（在线安全）。
- 媒体：`blobs/` 为内容寻址，增量 rsync/对象存储即可。
- 建议每日定时 + 保留 N 份（见 `manual/operations.md`）。
