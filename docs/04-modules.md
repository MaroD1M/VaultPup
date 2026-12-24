# 04 · 模块设计

## 1. 代码结构

```
src/vaultpup/
├── main.py                 # 入口：装配配置/DB/任务，供 uvicorn 与 worker 复用
├── config.py               # Pydantic Settings + YAML 覆盖
├── logging.py              # structlog 配置
├── db/
│   ├── models.py           # SQLAlchemy 模型
│   ├── schema.sql          # SQLite 参考 DDL（与 models 对齐）
│   ├── session.py          # engine/session 工厂（仅 SQLite）
│   ├── repository.py       # 查询封装（消息、媒体）
│   ├── search.py           # FTS5/LIKE 全文检索
│   ├── org_repo.py         # 标签/文件夹/收藏/备注
│   ├── reminders.py        # 提醒 CRUD/到期查询
│   ├── share_repo.py       # 分享令牌/公开读取/媒体范围/列表预览与汇总
│   ├── collection_repo.py  # 本地会话收集链接 CRUD、公开提交与配额
│   ├── custom_emojis.py    # 自定义表情缓存
│   ├── avatars.py          # Telegram 头像缓存
│   ├── users.py            # Web 账户资料/会话版本
│   └── migrate.py          # Alembic / create_all + 补列 + 搜索索引
├── ingest/
│   ├── bot_ingest.py       # aiogram dispatcher，接收转发/直发
│   ├── normalize.py        # Bot 消息 → 统一 MessageData
│   └── link_parser.py      # 管理员命令中识别 @/t.me 用户名（不抓取）
├── media/
│   ├── downloader.py       # 下载（Local Bot API 本地 file_path）
│   ├── dedup.py            # file_unique_id + SHA256 去重
│   ├── thumbs.py           # 缩略图/封面
│   └── stickers.py         # TGS/WebM/WebP 转换
├── sync/
│   ├── queue.py            # jobs 表入队/取任务/重试/退避
│   ├── worker.py           # 媒体下载/转码 worker
│   └── scheduler.py        # 增量同步、提醒（常用循环已由 runtime 管理；APScheduler 计划）
├── web/
│   ├── app.py              # FastAPI 工厂/生命周期/托管 bot-api 子进程
│   ├── routes.py           # 健康/消息/SPA 托管/子路由装配
│   ├── auth.py             # 密码哈希/会话签名/依赖
│   ├── auth_routes.py      # /api/login /logout /me
│   ├── profile_routes.py   # /api/me/profile /password /avatar
│   ├── appearance_routes.py # /api/appearance*（壁纸与外观跨设备同步）
│   ├── local_routes.py     # /api/local-*（本地回复/本地会话）
│   ├── setup.py            # /api/setup/*（一次性令牌保护）
│   ├── settings_routes.py  # /api/settings*（含导出/导入）
│   ├── system_routes.py    # /api/storage, /api/about, /api/backups, /api/backup, /api/logs
│   ├── access_routes.py    # /api/access/*
│   ├── security_routes.py  # /api/security/*（安全观察）
│   ├── search_routes.py    # /api/search
│   ├── saved_search_routes.py # /api/saved-searches
│   ├── bulk_routes.py      # /api/messages/bulk/*
│   ├── org_routes.py       # /api/tags|folders|favorites|messages/{id}
│   ├── reminder_routes.py  # /api/messages/{id}/reminder, /api/reminders
│   ├── custom_emoji_routes.py # /api/custom-emoji/{id}
│   ├── share_routes.py     # /api/share + /api/public/share/*
│   ├── collection_routes.py # /api/collections* + /api/public/collect/*
│   ├── local_storage.py    # 本地会话/收集附件统一落盘、限额、缩略图与清理
│   ├── csrf.py             # 双提交 CSRF 中间件
│   ├── views.py            # 无 dist 时的占位页
│   └── ws.py               # WebSocket 实时推送（进程内广播 Hub）
├── settings/
│   ├── service.py          # settings/secrets 读写（Fernet 加解密）
│   ├── bootstrap.py        # setup 令牌/引导状态
│   └── botapi_manager.py   # 托管/热重启 Local Bot API 子进程
├── access/
│   ├── policy.py           # 访问模式/规则判定（含 username 匹配）
│   ├── pending.py          # 未知来源登记与审批
│   ├── security.py         # 安全观察最小元数据、风险标记、保留期清理
│   ├── commands.py         # 管理员命令菜单/状态/检索/审批/任务
│   └── rate_limit.py       # 入库滑动窗口限流
└── export/
    ├── exporter.py         # JSON / HTML / 媒体 ZIP 导出
    ├── importer.py         # JSON/媒体包导入
    └── backup.py           # 备份/恢复/媒体孤儿清理

frontend/                   # 顶层 Vue 3 SPA（构建期 Node，产物由 web 静态托管）
├── src/
│   ├── views/            # Setup/Login/Overview/Chat/Local/Search/Library/Access/Jobs/Settings/Trash/Share
│   ├── components/       # AppLayout、shell/AppRail/ChatListPane、Message*、media、security 等
│   ├── lib/              # api、i18n、appearance、profile、chats、focus、下载名等
│   ├── router/           # 路由与守卫
│   ├── main.ts / App.vue / style.css
│   └── assets/           # 自托管字体与图标
├── package.json
└── vite.config.ts
```

## 2. 统一消息模型（核心契约）

所有来源都必须归一化为 `MessageData`，再交给 `repository.upsert_message()`：

```python
@dataclass
class MessageData:
    account_id: int
    source: Literal["forward"]        # 仅 Bot 转发/直发
    tg_chat_id: int
    tg_message_id: int | None
    sender_id: int | None
    sender_name: str | None
    # 转发来源（forward_origin 归一化）
    forward_kind: Literal["user", "hidden_user", "chat", "channel", "none"]
    forward_id: int | None
    forward_name: str | None
    forward_message_id: int | None
    message_link: str | None
    content_type: str          # text/photo/video/animation/document/audio/voice/sticker/video_note
    text: str | None
    caption: str | None
    entities: list[dict]         # 正文实体
    caption_entities: list[dict] # 说明文字实体
    media_group_id: str | None   # 相册聚合组
    # 上下文
    reply_to_message_id: int | None
    quote_text: str | None
    message_thread_id: int | None
    is_topic_message: bool
    date: datetime             # UTC
    edit_date: datetime | None
    is_deleted: bool           # 仅本地/管理员操作；Bot 收不到 Telegram 删除事件
    media: list["MediaRef"]    # 每个可下载媒体
    raw: dict                  # 原始 payload，便于回溯
```

`MediaRef`：

```python
@dataclass
class MediaRef:
    kind: str                  # photo/video/document/voice/sticker/...
    file_id: str | None        # Bot API file_id（来自 Local Bot API）
    file_unique_id: str | None
    file_name: str | None
    mime: str | None
    size: int | None
    width: int | None
    height: int | None
    duration: int | None
    sticker_format: str | None # static/webm/tgs
    sticker_emoji: str | None
```

## 3. 模块职责与接口

### 3.1 `ingest/bot_ingest.py`

- 按数据库凭据构造 aiogram `Bot`，session 的 API server 指向 `VAULTPUP_BOT_API_BASE`（`TelegramAPIServer.from_base(..., is_local=True)`）。
- 注册 `message / edited_message / channel_post / edited_channel_post` 处理器；默认**长轮询**，Webhook 为计划项（需公网 HTTPS）。
- 处理链：命令识别/管理员校验 → 访问策略（管理员自动放行）→ `normalize.from_aiogram` → `repository.upsert_message` → 每个 media 入队 `download`（`dedup_key=download:<media_id>`）→ WebSocket 广播。
- 幂等：`(account_id, tg_chat_id, tg_message_id)` 唯一，重复 update 不重复入库。
- **相册聚合（已实现）**：按 `media_group_id` 缓冲 0.8s 合并为一条；caption/entities 取首条；按 `message_id` 排序；空/服务消息跳过。
- **编辑同步（已实现）**：`edited_*` 更新 text/caption/entities 与 `edit_date`，旧内容写入 `message_revisions`；**删除不追踪**（Bot 收不到删除事件）。
- **限流（已实现）**：识别 429 `retry_after` 退避（ingest 重试 + 任务退避）；按 `ingest_rate_per_min`
  对发送者/聊天做滑动窗口计数，超限丢弃并审计。
- **管理员命令/审批（已实现）**：私聊内 `/menu /status /recent /find /jobs /pending /rules /allow /deny /mode`；pending 首次出现时给管理员发
  内联 `[允许][拒绝]`，回调严格校验 `admin_tg_id`。
- 能力边界详见 `docs/12-bot-capability-matrix.md`。

```python
async def on_message(msg: aiogram.types.Message) -> None: ...
```

### 3.2 MTProto（已移除）

出于账号封禁/ToS 风险，**不接入个人账号**：不实现 Telethon 登录、不抓 `t.me` 链接、不同步历史。
所有归档来源均为用户**主动转发给 bot** 的消息。管理员命令仍可解析 `@username` / `t.me` 用户名来写白名单规则，
但不会发起任何网络抓取。

### 3.3 `ingest/normalize.py`

- 纯函数，无 IO，**最易测试**。
- 处理 Bot API 消息对象到 `MessageData` 的映射（`from_aiogram`）。
- `forward_origin` 各类型（`MessageOriginUser/HiddenUser/Chat/Channel`）统一到 `forward_kind/id/name`。
- 计算 `message_link`（公开频道 `t.me/<user>/<id>`；私有 `t.me/c/<internal>/<id>`，尽力而为）。
- 保留 `entities` 与 `caption_entities`；渲染白名单见 `docs/12`（含 underline/strikethrough/spoiler/blockquote/custom_emoji）。

### 3.4 `media/downloader.py`

- 拿 Local Bot API 返回的 `file_path`（本地绝对路径），复制到临时目录后交给 `dedup` 写入 `blobs/`。
- 返回临时文件路径与大小；SHA256、blob 写入与 `pending → downloading → ready | failed` 状态机由 worker 编排。
- 单文件上限、下载/转码并发、磁盘配额、file_unique 复用、单任务超时已实现。

### 3.5 `media/dedup.py`

- 内容层（已实现）：下载后计算 `sha256`，相同内容复用同一 `blobs/<sha256>`。
- 协议层（已实现）：按 `telegram_file_unique_id` 提前命中复用。
- `blobs/<sha256>` 为唯一物理副本；`media.blob_path` 指向 blob。

### 3.6 `media/stickers.py`

- TGS：`rlottie_python.LottieAnimation.from_tgs()` → 导出动画 WebP；产物格式可由 `sticker_format` 配置（webp/gif）。
- WebM（VP9+alpha）：保留原文件，前端 `<video>` 播放；可选转 WebP 缩略。
- WebP：静态或动态，直接透出。
- 产物存 `media/stickers/`，带 `format` 元数据。

### 3.7 `sync/queue.py` + `sync/worker.py`

- `jobs` 表即队列：`type(download/transcode/sync/export)`, `payload(JSON)`, `status`, `attempts`,
  `next_run_at`, `last_error`。
- 当前实现（单 worker）：先 `reap_stale` 回收租约超时的 running，再
  `SELECT ... WHERE status='pending' AND next_run_at<=now ORDER BY priority,id LIMIT n` 并置 `running` +
  `locked_by/locked_until`；`dedup_key` 唯一防重复入队。
- 失败指数退避（1m,5m,30m,2h…），超过 `max_attempts` 标 `failed`，可在任务页手动重试。
- Bot API `429 retry_after`：按指定秒数等待后重试（与通用 BACKOFF 合并）。
- 多 worker 时可升级为 SQLite `BEGIN IMMEDIATE` 单写者领取（接口不变）。

### 3.8 `web/` 与 `db/repository.py`

- 已实现页面/路由：概览（`/`）、消息流（`/messages`）、来源会话（`/chat/{id}`）、本地会话（`/local`）、搜索、整理、回收站、访问控制、任务、设置、消息详情（`/message/{id}`、`/m/{id}`）、公开分享（`/s/{token}`）、公开收集（`/c/{token}`）、引导/登录。
- 前端公共页：`PublicShell.vue` 统一 `/s/` 与 `/c/` 头部、背景、语言切换；`ShareStatusMeta`/`CollectionStatusMeta` 复用状态徽标；`CollectionLinkPanel` 负责本地会话收集链接创建/暂停/恢复/撤销。
- 账户与外观：`/api/me/*` 管理账户资料/密码/头像；`/api/appearance*` 同步壁纸与外观参数；本地回复/会话在 `/api/local-*`，本地消息支持公开分享（`scope_type=local_message`）。
- 媒体路由：`/media/{media_id}`（鉴权后直接返回文件或缩略图）；贴纸按转码产物返回。
- 搜索（已实现）：`db/search.py`（FTS5 trigram / LIKE 回退）；`GET /api/search` 支持 offset/type/chat_id；保存搜索 + 批量收藏/标签/文件夹/删除/JSON 导出。
  `next_offset`；前端 `/search` 高亮/过滤/加载更多。
- 整理（已实现）：`db/org_repo.py` + `/api/tags|folders|favorites`、`/api/messages/{id}`、tags/favorite/note、
  文件夹 PATCH 重命名/移动；前端 `/library` 与消息详情模态。
- 提醒（已实现）：`db/reminders.py` + `/api/reminders`，runtime 30s 调度通知管理员；详情/Library UI。
- 分享（已实现）：`db/share_repo.py` + `/api/share` 与公开 `/api/public/share/{token}`；前端 `/s/{token}` 页。
- 收集（已实现）：`db/collection_repo.py` + `/api/collections*` 与公开 `/api/public/collect/{token}`；前端 `/c/{token}` 页；提交内容写入本地会话并记录 `origin=collection`。
- 自定义表情（已实现）：`db/custom_emojis.py` + `/api/custom-emoji/{id}`；实体入队下载、前端 RichText 渲染。
- 消息列表（已实现）：`GET /api/messages?limit=&cursor=&chat_id=` 按 id 倒序增量加载；`GET /api/chats` 返回来源聊天聚合。
- 通知（已实现）：`notify_admin_on_ingest` bot 回执。

### 3.9 `settings/` 与 `web/setup.py`

- `bootstrap`：首次启动生成一次性 `setup_token` 并写入 `/data/SETUP_TOKEN`（令牌值不写入日志，仅写入文件），未完成引导时仅开放 `/setup`。
- `service`：读写 `settings`（明文配置）与 `secrets`（Fernet 加密机密：bot_token/api_hash 等）。
- `botapi_manager`：应用启动/凭据/代理变更时**拉起重启** `telegram-bot-api --local` 子进程；配置代理时
  用 `proxychains4` 包裹，使其 Telegram 出站走代理（本地 127.0.0.1 直连）。
- 配置来源：运行期以数据库为准；环境变量完整时首次启动一次性导入并跳过向导，否则走 `/setup`。

### 3.10 `access/`

- `policy.evaluate(kind, tg_id, username=...) -> allow|deny|pending`：按访问模式与 `access_rules` 判定；
  支持按 `tg_id` 或 `username`（大小写不敏感）匹配，显式 deny 优先。
- `pending.observe(...)`：未知来源登记/刷新 `pending_requests`，通知管理员（站内 + 可选 bot 内联按钮）。
- `commands`：`/menu /status /recent /find /jobs /pending /rules /allow /deny /mode`，仅管理员私聊可用；`/id` 对所有私聊用户开放；写操作写 `audit_log`。
- `rate_limit`：按发送者/聊天的滑动窗口入库限流（`ingest_rate_per_min`，默认 30/min）。
- **管理员身份**：设置项 `admin_tg_id`（Web 设置页填写，`/start` 确认）；入库时管理员自动放行；
  命令与内联审批只接受该 Telegram 用户 ID（Web 管理员账号与 Telegram ID 是两套身份）。
- 钩子位置：`bot_ingest` 归一化**之前**调用策略，命中 `pending` 则不入库、仅登记。
- 频道前提：bot 需为频道管理员才收到 `channel_post`；群受隐私模式影响（详见 `docs/12`）。

### 3.11 队列认领（DB 队列）

- 领取即设 `locked_by/locked_until`（租约 300s），`reap_stale` 超时回收。
- `dedup_key` 去重（pending/running/done/failed 均视为已存在，避免唯一键冲突）。
- 目前单 worker 串行处理；扩展多 worker 时再引入心跳续租与 `BEGIN IMMEDIATE` / `SKIP LOCKED`。

## 4. 关键时序：转发 → 落盘 → 展示

```
User  ──forward──► Telegram ──► LocalBotAPI ──► BotIngest
BotIngest ─► normalize ─► repository.upsert_message (tx)
                       └► queue.enqueue(download, media_ids)
MediaWorker ─► downloader.fetch ─► dedup.put_blob ─► thumbs/stickers
            └► repository.mark_media_ready
Browser(SPA) ─► GET /api/messages ─► repository.list_messages ─► JSON ─► 前端渲染 ─► /media/{id}
```

## 5. 并发与一致性

- 入库使用单事务：先 `messages` 再 `media`（外键），保证原子。
- 媒体下载异步、可重入；`media.status` 驱动 UI 显示「下载中/失败重试」。
- 同一文件并发下载由去重表 + 唯一约束兜底（后到者复用）。
- SQLite 写并发用 WAL + 单写队列，不引入外部数据库连接池。

## 6. 扩展点（设计，未实现）

> 以下协议目前仅为设计草案；搜索已有函数式实现 `db/search.py`，但尚未抽象为 `SearchBackend` 协议。

- `IngestSource` 协议：新增来源（如 RSS、网页）只需实现 `to_message_data()`。
- `SearchBackend` 协议（**计划**）：SQLite FTS / Meilisearch 可插拔（当前为函数模块）。
- `StorageBackend` 协议（计划）：本地 / S3 兼容（媒体 blob）。
- 通知：bot 回执已实现；Webhook 与可插拔 `Notifier` 协议为计划。
