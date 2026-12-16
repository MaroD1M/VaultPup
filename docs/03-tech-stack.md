# 03 · 技术栈与选型（已定稿）

> 本文档为**决策记录（ADR）**。三项关键决策：**前端 Vue SPA**、**数据库仅 SQLite（WAL）**、
> **队列使用 DB 持久化任务表**。选择标准：单镜像、零外部依赖优先、可持久化、能实现高品质 UI/UX。
> **身份边界（安全）**：只使用 Bot 身份，同一时间仅一个 Bot，可在设置中更换凭据；不接入个人账号（无 Telethon/MTProto 会话），不做多账号/多 Bot。

## 1. 总览

| 层 | 选型 | 版本基线 | 说明 |
|---|---|---|---|
| 语言 | Python | 3.12 | 单进程内 Bot 接入 + Worker |
| Bot 框架 | aiogram | 3.x | 异步，`base_url` 指向 Local Bot API |
| Web 框架 | FastAPI + Uvicorn | 0.115+ | 异步、OpenAPI、静态托管 SPA |
| **前端** | **Vue 3 + TypeScript + Vite** | Vue 3.5 / Vite 6 | 组件化聊天 UI；虚拟滚动已接入 |
| 前端 UI | **Tailwind CSS + Reka UI** | - | 无障碍 Dialog/菜单；Tailwind 样式 |
| 前端状态/数据 | **Pinia + TanStack Query** | - | 保存搜索等查询/缓存/失效 |
| 前端虚拟列表 | **vue-virtual-scroller** | 3.x | 消息流 DynamicScroller |
| 实时 | WebSocket | - | 新消息/任务进度推送 |
| 动画 | CSS / SVG | - | 轻量加载/空态动效；TGS 仍由后端转 WebP |
| PWA | **vite-plugin-pwa** | - | Manifest、离线 App Shell、自动更新 |
| ORM | SQLAlchemy | 2.0 | 同步 worker，异步可选 |
| 迁移 | Alembic | 1.13+ | 仅 SQLite |
| 校验 | Pydantic | v2 | 配置与 API 模型 |
| **数据库** | **SQLite（WAL）** | 3.45+ | 唯一数据库，零配置、单机自托管 |
| 全文检索 | SQLite FTS5(trigram)，不可用时 LIKE 回退 | - | 已实现 `db/search.py` |
| **队列** | **DB 持久化 jobs 表（自建）** | - | 无额外容器，跨重启可靠 |
| 调度 | 轻量 asyncio 循环；APScheduler **（计划，未加入依赖）** | - | 提醒每 30s 检查；增量同步仍计划 |
| 图片 | Pillow（+ 可选 pillow-heif） | - | 缩略图；HEIC 为计划/未验证 |
| PDF | pypdfium2 | - | 文档首页缩略图 |
| 视频/音频 | FFmpeg | 7.x | 转码、抽帧、GIF |
| 贴纸后端 | rlottie-python | - | TGS→WebP/GIF |
| HTTP 客户端 | httpx | 0.27+ | 调用 Local Bot API |
| 进程管理 | supervisord | 4.x | 守 uvicorn；bot-api 由应用托管 |
| 代理 | proxychains4 | 4.16 | 可选：包裹 bot-api 使其 Telegram 出站走代理 |
| Bot API | tdlib/telegram-bot-api | latest | `--local` 大文件支持 |
| 加密 | cryptography (Fernet) | 43+ | 密钥/会话加密落库 |
| 日志 | structlog | 24+ | 结构化 + 脱敏 |
| 测试 | pytest + pytest-asyncio + respx | - | 单元/集成 |
| 质量 | ruff + mypy + pre-commit + pip-audit | - | ruff/mypy/pip-audit 已接入 CI；Python 锁文件 |

## 2. 决策一：前端 Vue 3 SPA（取代 Jinja2+HTMX）

### 选择

**Vue 3 + TypeScript + Vite**，UI 使用 **Tailwind CSS**。界面字体使用自托管 `Inter Variable` + `Noto Sans SC Variable`（Fontsource，按 unicode-range 按需加载），不依赖外部字体 CDN；等宽区域使用系统等宽字体栈，emoji 使用系统彩色 emoji 回退。已接入 `vue-virtual-scroller`、`@tanstack/vue-query`、`reka-ui`、PWA（`vite-plugin-pwa`）。Pinia 用于跨页选择状态，实时 **WebSocket** 已实现。

### 理由

- 目标是「像 Telegram 的高品质聊天体验」：虚拟滚动、媒体网格/灯箱、贴纸动画、实时追加、
  键盘快捷键、深色模式、移动端适配——SPA + 组件化远比服务端模板容易达到高质量。
- shadcn-vue 基于 Reka UI，可访问性（键盘/ARIA）与可定制性优于成品 UI 库；Tailwind 便于统一设计令牌。
- Vue 3 生态成熟、上手快，团队协作友好；也能直接复用社区聊天/虚拟列表模式。

### 仍满足「单镜像」

- Dockerfile 增加 `node:22-alpine` 构建阶段：`npm ci && npm run build` 产出静态文件。
- 静态文件复制进最终镜像，由 FastAPI（`StaticFiles` + SPA fallback）或镜像内 Nginx 提供。
- 最终仍是一个镜像、一个 compose service；Node 仅存在于构建阶段，运行时不依赖 Node。

### 代价

- 引入前端构建链与类型/接口契约（需维护 OpenAPI 生成的 TS 类型）。
- 通过 `openapi-typescript` 从 FastAPI OpenAPI 自动生成前端类型，减少不一致。

## 3. 决策二：数据库仅 SQLite（WAL）

### 选择

- **唯一数据库：SQLite**（WAL，单文件 `/data/db/vaultpup.db`），开箱即用、零运维。
- 不再支持、不测试其它数据库；不提供切库开关或外部数据库连接串。

### 理由

- 核心目标是「单镜像、持久化、全部在应用内配置」——SQLite 无需额外容器与凭据，最契合。
- 个人归档读多写少，SQLite WAL 足够；媒体文件在文件系统，不压数据库。
- 全文检索（已实现）：SQLite **FTS5 `trigram`** external content 表 + 触发器同步 + 启动回填，对中文子串友好；
  查询短于 3 字符或 FTS5/trigram 不可用时回退参数化 `LIKE`。
- 不引入横向扩展/外部数据库目标；如需更强排序可后续加 jieba 预分词，仍基于 SQLite。

### 约束（详见 05）

UTC 时间、JSON 用通用 `JSON`、FTS 走适配层、upsert 使用 SQLite 方言。

## 4. 决策三：DB 持久化任务队列（不引入 Redis）

### 选择

**自建 `jobs` 表队列**：字段含 `status / priority / attempts / max_attempts / next_run_at /
locked_by / locked_until / dedup_key / last_error`。

- 领取：SQLite 使用 `BEGIN IMMEDIATE` 保证单写者语义。
- 可靠性：`locked_until` 租约 + `reap_stale` 超时回收（当前无心跳续租）；超过重试上限进 `failed`（死信）。
- 去重：`dedup_key` 唯一，避免同一媒体重复入队。
- 抽象 `QueueBackend` 接口，未来可替换为 Redis/arq 而不改业务。

### 理由

- **单镜像**：不增加 Redis 容器，避免第二服务与持久化运维。
- **持久化**：任务在数据库中，重启不丢。
- **单库**：只依赖 SQLite，无跨数据库分支。
- 个人归档量级下，DB 队列吞吐完全够用；真到瓶颈再换 Redis。

## 5. 为什么 Python（而非 Go）

- 上游可借鉴项目多为 Python；aiogram 覆盖 Bot 身份与媒体下载。
- FastAPI 直接托管 SPA 静态资源、WebSocket，减少进程/组件。
- 备选 Go（gotd/td）性能更好，但媒体/贴纸/前端需更多自研；留作未来拆分 ingest/worker 的选项。

## 6. 为什么自建 Local Bot API Server

- 官方 `--local`：下载/上传均至 **2000MB**，且保持 **bot 独立身份**（封号风险低）。
- 由**应用进程托管其生命周期**（见 02/11），从而支持在应用设置界面里填写 `api_id/api_hash`，无需重启容器。

## 7. 依赖清单

### 后端 `pyproject.toml`（摘要）

```toml
requires-python = ">=3.12"
dependencies = [
  "aiogram>=3.13",
  "fastapi>=0.115", "uvicorn[standard]>=0.30",
  "sqlalchemy>=2.0", "alembic>=1.13",
  "pydantic>=2.8", "pydantic-settings>=2.4", "pyyaml>=6",
  "httpx>=0.27", "pillow>=10.4", "pillow-heif>=0.18", "pypdfium2>=4.30",
  "rlottie-python>=1.3",
  "cryptography>=43", "structlog>=24",
]
[project.optional-dependencies]
dev = ["pytest", "pytest-asyncio", "respx", "ruff", "mypy", "pre-commit", "pip-audit"]
```

### 前端 `frontend/package.json`

**当前已落地**：`vue`、`vue-router`、`pinia`、`vue-virtual-scroller`、`@tanstack/vue-query`、`reka-ui`、`@fontsource-variable/inter`、`@fontsource-variable/noto-sans-sc`、`vite-plugin-pwa` + `vite`/`typescript`/`tailwindcss`。
TanStack Query 用于保存搜索；Reka UI 用于保存搜索对话框；PWA 生成离线 Shell。

**后续可选**：`openapi-typescript`、更多 Reka UI 组件化。均为纯前端依赖，不影响单镜像。

**国际化**：当前使用自研轻量 `lib/i18n.ts`（`zh`/`en` 词表 + 响应式 `locale` + `localStorage` 持久化，
零依赖）；若后续文案规模增大，可平滑替换为 `vue-i18n`。

## 8. 系统级依赖（运行镜像）

- `ffmpeg`（含 `libwebp`）、`telegram-bot-api`、`proxychains4`（代理可选）、`libssl3/zlib1g/libstdc++6`、`ca-certificates`、`curl`、`tini`、`supervisor`。
- 构建期额外：`cmake/g++/make/git/gperf/zlib1g-dev/libssl-dev`、`node:22-slim`（前端构建阶段）。

## 9. 环境/镜像矩阵

| 项 | 值 |
|---|---|
| 基础镜像 | `python:3.12-slim-bookworm`（+ `node:22-alpine` 构建阶段） |
| 架构 | amd64 / arm64 |
| 暴露端口 | `8080`（Web/API/WS） |
| 内部端口 | `8081`（Local Bot API） |
| 数据卷 | `/data` |

## 10. License

| 上游 | 许可 | 用法 |
|---|---|---|
| `tdlib/telegram-bot-api` | Boost 等 | 独立可执行文件随镜像分发 |
| aiogram/FastAPI/Vue 等 | MIT/BSD/Apache | 直接依赖 |
| `GeiserX/Telegram-Archive`、`Ajaxy/telegram-tt`、`morethanwords/tweb` | GPLv3 | **仅借鉴设计，不复制代码** |
| rlottie / reka-ui / tailwind / Fontsource | MIT/BSD | 直接依赖 |
| Inter / Noto Sans SC | SIL OFL 1.1 | 自托管界面字体（Fontsource 分发） |
