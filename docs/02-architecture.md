# 02 · 总体架构

> 三项已定决策（详见 03）：前端 **Vue 3 SPA**、数据库 **仅 SQLite（WAL）**、
> 队列 **DB 持久化 jobs 表**。配置与密钥改为**入库并在应用设置界面管理**（详见 11）。

## 1. 系统上下文

```
                ┌───────────────────────────────────────────────┐
                │  浏览器：Vue 3 SPA（聊天流 / 设置 / 访问控制）  │
                └───────────────▲───────────────┬───────────────┘
                      HTTP/WS   │               │ 静态资源
┌──────────────┐  Bot API(HTTP) │        ┌───────▼─────────────────────────────┐
│ Telegram 云  │◄──────────────┼───────►│            VaultPup 单容器            │
│   (Bot)      │               │        │ ┌──────────────┐ ┌────────────────┐ │
└──────────────┘               │        │ │ Local Bot API│ │ FastAPI+Uvicorn│ │
                               │        │ │ (:8081 子进程)│ │ (:8080 主进程) │ │
                               │        │ └──────┬───────┘ └───────┬────────┘ │
                               │        │        │ 内部 HTTP       │          │
                               │        │ ┌──────▼──────────────────▼───────┐ │
                               │        │ │ 应用核心：ingest / normalize /   │ │
                               │        │ │ media / jobs / settings / access │ │
                               │        │ └──────┬───────────────┬───────────┘ │
                               │        │   ┌────▼─────┐  ┌──────▼───────┐    │
                               │        │   │ SQLite   │  │ media/ 目录   │    │
                               │        │   └──────────┘  └──────────────┘    │
                               │        │   ┌──────────────────────────────┐ │
                               │        │   │ /data: secrets+encryption    │ │
                               │        │   └──────────────────────────────┘ │
                               └────────┴──────────────────────────────────────┘
```

## 2. 组件职责

| 组件 | 职责 | 进程 |
|---|---|---|
| **FastAPI/Uvicorn** | SPA 静态托管、REST API、WebSocket、生命周期、托管 bot-api 子进程 | 主进程 |
| **Local Bot API Server** | 代理 Bot API，突破文件大小限制，提供本地 `file_path` | 应用管理的子进程 |
| **应用核心** | Bot 接入、归一化、媒体下载/转码、任务队列、设置与访问控制 | 主进程内 async 任务 |
| **SQLite** | 结构化数据、设置/密钥、任务队列；SQLite FTS5（trigram）搜索，不可用时回退 LIKE | 内嵌文件 |
| **media/** | 媒体 blob、缩略图、贴纸转码产物 | 文件系统 |
| **Vue SPA** | 聊天式浏览/搜索/整理、设置中心、分享、白名单审批、任务状态、虚拟滚动 | 浏览器 |

## 3. 单镜像进程模型（支持 UI 配置）

```
容器 PID 1: supervisord
└── uvicorn vaultpup.web.app:app  (主进程, :8080)
      ├── 启动时读取 DB 设置（setup 模式则只开放 /setup）
      ├── 子进程: telegram-bot-api --local (:8081)   ← 凭据来自 DB，可热重启
      ├── 后台任务: BotIngest / MediaWorker / ReminderLoop（APScheduler Scheduler 为计划）
      └── 静态托管: frontend/dist (SPA fallback)
```

关键点：

- **Bot API 子进程由应用托管**：`api_id/api_hash` 存在数据库→引导完成或修改后**热重启**子进程，
  无需重启容器（详见 11 §4）。
- Bot 客户端（aiogram）连容器内 `http://127.0.0.1:8081`，获得大文件能力。
- supervisord 只守一个主进程，简化进程管理。

## 4. 启动模式

| 模式 | 触发 | 行为 |
|---|---|---|
| `setup` | 数据库未标记 `onboarded` | 仅 `/setup`，校验一次性令牌；不启动 bot |
| `running` | 已完成引导 | 启动 bot-api、ingest、worker、提醒循环（APScheduler 为计划） |

环境变量一次性导入已实现：完整凭据/管理员密码时直接进入 `running`；不完整则回退 `/setup`。

## 5. 数据流

### 5.1 转发给 bot

```
用户转发 → Telegram → LocalBotAPI(:8081) → BotIngest
  → access 校验(白名单/待审批) → normalize() → MessageData
  → repository.upsert_message (tx) → queue.enqueue(download)
  → MediaWorker: 本地 file_path → sha256 去重(blobs/) → 缩略图/贴纸转码
  → WS 推送 → 浏览器聊天流实时更新
```

### 5.2 仅 Bot 身份（范围约束）

```
不接入个人账号 / 不抓 t.me 链接 / 不同步历史
  （账号风险高；如需更多来源，由用户主动转发给 bot）
```

可归档/忽略/非目标的消息类型、更新、实体与限流，见 `docs/12-bot-capability-matrix.md`。

### 5.3 设置与访问控制

```
/setup 向导 或 Settings 页面 → settings/secrets(加密) 入库
  → 变更生效: 热重启 bot-api；worker 每批读取配置（并发/配额/缩略图/贴纸格式）
未知来源 → pending_requests → 管理员批准 → access_rules → 开始归档
```

## 6. 目录与挂载

```
/data/
├── db/vaultpup.db
├── media/{blobs,thumbs,stickers,tmp}
├── encryption.key       # 密钥（务必与备份同存）
├── SETUP_TOKEN          # 首启一次性令牌（完成后删除）
├── logs/
└── backups/
```

## 7. 关键设计决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 单镜像 | 单镜像多进程 | 部署简单；`down/up` 持久化 |
| 前端 | Vue 3 SPA（构建期 Node） | 高品质聊天 UI/UX；运行时无 Node |
| Bot 接入 | 自建 Local Bot API（应用托管） | 大文件 + 可 UI 配置 |
| 数据库 | 仅 SQLite（WAL） | 零配置、单机自托管；不引入外部数据库 |
| 队列 | DB jobs 表 | 无 Redis、跨重启持久 |
| 配置 | 入库 + 设置界面 | 减少 env、持久化 |
| 身份 | **仅 Bot、单 Bot**（无个人账号/MTProto；可更换凭据） | 规避账号封禁与 ToS 风险 |
| 访问控制 | 白名单 + 待审批 | 防止未知来源写入 |
| 去重 | SHA256（file_unique_id 作索引） | 内容寻址、跨来源稳定识别 |

## 8. 失败与降级

- Local Bot API 启动失败 → 应用记录并自动重试；设置开启后回退官方 Bot API（20MB 限制），Local 恢复自动切回。
- Bot token 失效/被吊销 → 设置页更新后热重启 bot-api 与 Bot 会话。
- 数据库迁移/初始化失败 → 当前实现记录 warning 后继续启动（fail-open）；`/healthz` 仅在 `SELECT 1` 失败时降级，迁移失败需看启动日志。生产升级前先备份并检查迁移输出。
- 前端构建失败 → 镜像构建阶段即失败，不产出坏镜像。
