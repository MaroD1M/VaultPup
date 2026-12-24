# 13 · 开发与维护指南

> 面向第一次改 VaultPup 的开发者与长期维护者。本文只描述**当前仓库已存在**的结构、命令与约束；
> Docker 构建、真实 Telegram / Local Bot API 联调仍需按
> [`verification-runbook.md`](verification-runbook.md) 在实机验证。功能状态以
> [`README.md`](README.md) 的「已实现 / 计划 / 非目标」约定为准。

## 1. 先理解边界

VaultPup 是**单容器、单进程主应用、单 Bot、仅 SQLite** 的自托管归档：

- 主进程：`uvicorn vaultpup.web.app:app`（FastAPI + 静态托管 SPA + WebSocket）。
- 子进程：`telegram-bot-api --local`，由 `settings/botapi_manager.py` 按数据库凭据托管，可热重启。
- 数据库：只有 SQLite（WAL）；任务队列是 `jobs` 表，不引入 Redis。
- 身份：仅 Bot，不支持个人账号 / MTProto；同一时间只运行一个 Bot，可在设置中更换凭据。
- 前端：Vue 3 + TypeScript + Vite 构建成 `frontend/dist`，运行期由 FastAPI 托管，无 Node 运行时。

代码依赖方向应保持：

```
web (HTTP/WS/序列化)
  → db 仓储 / settings / access / sync / export
      → db.models / db.session
前端 → frontend/src/lib/api.ts → 后端 REST/WS
```

约束：

- 业务数据访问走 SQLAlchemy ORM 与 `db/` 仓储函数；原生 SQL 仅限 `db/search.py` 的 FTS DDL/查询。
- 路由保持“薄”：参数校验、限流/权限、调用仓储、序列化、映射 HTTP 状态码；不要在路由里写长事务或网络 IO。
- 媒体下载 / 转码等慢操作放到 `sync/worker.py` 的任务里，不在请求事务内执行。
- 前端不要绕开 `lib/api.ts` 直接写 `fetch`；写请求的 CSRF、错误解析、凭证都应由它统一处理。

## 2. 仓库布局

```
src/vaultpup/
├── main.py              # CLI 入口：db / backup / config / media
├── config.py            # VAULTPUP_* 环境变量 > .env > config.yaml > 默认值
├── runtime.py           # worker / 提醒 / 定时备份 / Bot 生命周期
├── dto.py               # MessageData、MediaRef 等统一契约
├── db/
│   ├── models.py        # SQLAlchemy 2.0 模型（schema 事实来源）
│   ├── schema.sql       # SQLite 参考 DDL（需与模型同步）
│   ├── session.py       # engine / WAL / session_scope
│   ├── repository.py    # 消息、聊天、媒体等基础仓储
│   ├── org_repo.py      # 标签、文件夹、收藏、备注
│   ├── search.py        # FTS5 trigram / LIKE 回退
│   ├── migrate.py       # Alembic 升级桥接 + 旧库补列/索引
│   └── ...              # reminders / share_repo / saved_searches / custom_emojis
├── ingest/              # bot_ingest / normalize / link_parser
├── media/               # downloader / dedup / thumbs / stickers
├── sync/                # queue / worker / scheduler
├── settings/            # service / bootstrap / crypto / botapi_manager / proxy
├── access/              # policy / pending / commands / rate_limit
├── export/              # exporter / importer / backup
└── web/
    ├── app.py           # FastAPI 工厂、lifespan、中间件
    ├── routes.py        # 主路由、子路由装配、SPA 兜底
    ├── auth.py          # scrypt 密码、HMAC 会话、require_user
    ├── csrf.py          # 双提交 CSRF 中间件
    ├── maintenance.py   # 维护模式中间件
    ├── ws.py            # 单进程广播 Hub
    └── *_routes.py      # 各领域 HTTP 路由

frontend/src/
├── views/               # 页面级组件（Chat/Search/Library/...）
├── components/          # 业务组件
├── components/brand/    # BrandMark / BrandLockup（唯一品牌标记来源）
├── components/ui/       # 共享基础组件（AppButton/PageHeader/EmptyState/InfoTip/...）
├── lib/api.ts           # 唯一 API 客户端（含 CSRF）
├── lib/i18n.ts          # zh/en 文案
├── router/index.ts      # 路由与登录/引导守卫
└── style.css            # Tailwind 组件类与主题 token

alembic/versions/        # 0001_initial ... 0009_soft_delete
tests/                   # pytest（默认独立临时 /data）
e2e/smoke.py             # Playwright 冒烟
e2e/visual_regression.py # 像素 + ARIA/键盘回归
scripts/visual-regression.sh
scripts/                 # verify-local.sh / e2e-smoke.sh
docs/ manual/            # 设计与运维文档
```

运行数据目录（`VAULTPUP_DATA_DIR`，默认 `/data`）包含 `db/vaultpup.db`、`media/`、`encryption.key`、
`SETUP_TOKEN`、`logs/`、`backups/`；不要提交到版本库。

## 3. 本地开发

前置：Python 3.12+；前端需要 Node/npm（CI 使用 Node 22）；E2E 额外需要 Python Playwright 与 Chromium。

### 3.1 安装与常用命令

```bash
make install          # 创建 .venv，安装 -e ".[dev]" + frontend npm ci
make test             # PYTHONPATH=src pytest -q
make lint             # ruff check src tests
make fmt              # ruff format src tests
make type             # mypy src
make build            # npm --prefix frontend run build → frontend/dist
make check            # compileall + pytest + 前端构建
make verify           # scripts/verify-local.sh（本地预检，不启动长驻服务）
make clean-local      # 清理缓存、.mypy/.ruff/.pytest、frontend/dist
```

等价的手工命令：

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
.venv/bin/python -m ruff check src tests
.venv/bin/python -m ruff format src tests
.venv/bin/python -m mypy src
npm --prefix frontend ci
npm --prefix frontend run build
```

CI（`.github/workflows/ci.yml`）实际执行 `ruff check src tests`、`mypy src/vaultpup`、`pip-audit`、
`compileall src tests`、`pytest -q` 与前端 `npm ci && npm run build`。`make verify` 只覆盖
`verify-local.sh` 中的检查，不等于全量 CI；发布前至少跑 `make check` + `make lint` + `make type`。

### 3.2 启动后端

```bash
# 建议使用临时数据目录，避免污染 /data
VAULTPUP_DATA_DIR=/tmp/vaultpup-dev \
PYTHONPATH=src \
.venv/bin/uvicorn vaultpup.web.app:app --host 127.0.0.1 --port 8080 --reload
```

首次启动会执行 `db.migrate.upgrade()`；未完成引导时只开放 `/setup`，令牌会写入
`$VAULTPUP_DATA_DIR/SETUP_TOKEN`（日志仅提示路径，不输出令牌值）。健康检查：`curl -fsS http://127.0.0.1:8080/healthz`。
数据库命令：

```bash
# 本地直接升级
VAULTPUP_DATA_DIR=/tmp/vaultpup-dev PYTHONPATH=src .venv/bin/vaultpup db upgrade
VAULTPUP_DATA_DIR=/tmp/vaultpup-dev PYTHONPATH=src .venv/bin/vaultpup db check

# Docker 部署环境
make db-upgrade
make db-check
```

### 3.3 前端开发

```bash
npm --prefix frontend run dev    # Vite :5173，代理 /api /healthz /media 到 :8080
npm --prefix frontend run build  # 生成 frontend/dist
```

Vite 开发代理当前只覆盖 `/api`、`/healthz`、`/media`。若要验证 WebSocket `/ws`，优先
`make build` 后由后端 8080 直接托管 `frontend/dist`，避免开发代理差异。前端没有单独的
`typecheck` 脚本，构建命令是 `vite build`。

### 3.4 像素 / ARIA 视觉回归

```bash
make visual                         # 对比 28 个固定场景 + 8 项键盘/可访问性检查
make visual-update                  # 有意更新基线（e2e/visual-baseline/）
make docs-screenshots               # 重新生成 README 预览图（docs/screenshots/）
make hero                           # 重新生成静态/动态横幅
VAULTPUP_PYTHON=/path/to/python bash scripts/visual-regression.sh
```

- 使用固定合成数据、固定日期、英文、`prefers-reduced-motion`，避免时间/语言导致漂移。
- 每个场景同时保存像素基线 `.png` 与屏幕阅读器可访问树基线 `.aria.yml`。
- 像素比较容忍 0.35% 变化像素（仅用于字体抗锯齿/1px 布局舍入）；ARIA 树需完全一致。
- 基线受字体/渲染环境影响；更新前必须在与 CI/发布环境一致的 Chromium 上复核。

### 3.5 E2E 冒烟

```bash
python3 -m pip install playwright
python3 -m playwright install --with-deps chromium
bash scripts/e2e-smoke.sh                 # 自动使用临时 VAULTPUP_DATA_DIR
bash scripts/e2e-smoke.sh --keep --timeout 40
VAULTPUP_PYTHON=/path/to/python bash scripts/e2e-smoke.sh
```

`e2e/smoke.py` 会启动临时 uvicorn、写入最小管理员/消息数据，用 headless Chromium 覆盖登录、
消息流、搜索高级筛选、批量操作/撤销、回收站、移动导航与 PWA。若 `frontend/dist` 不存在，脚本会
尝试 `npm ci && npm run build`。诊断产物可用 `VAULTPUP_E2E_ARTIFACTS=/tmp/vaultpup-e2e` 指定。

## 4. 添加后端能力

### 4.1 新增一个 HTTP 路由

1. 在对应的 `src/vaultpup/web/<domain>_routes.py` 中添加端点。需要登录的模块通常：
   ```python
   router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])
   ```
   单端点也可用 `_: str = Depends(require_user)`。
2. 新模块必须先在 `src/vaultpup/web/routes.py` 顶部导入，再在 SPA 兜底
   `@router.get("/{full_path:path}")` **之前** `router.include_router(...)`；否则会被 SPA 吃掉。
3. 路由内做参数范围限制（参考 `list_messages` 的 `max(1, min(limit, 200))`）、业务校验（`ValueError` → 400、
   `LookupError` → 404）与序列化（`web/serialize.py` 的 `message_dict` / `job_dict`）。
4. 公开只读接口单独建 `public_router` 且只提供 GET（参考 `web/share_routes.py`）；公开写接口必须独立 token/表（参考 `web/collection_routes.py`），只写不读、限定路径 CSRF 豁免，并配置限流/配额/密码与持久化约束。
5. 写操作位于 `/api/*` 会自动受 CSRF 中间件保护；登录与 `/api/setup/*` 已豁免。前端通过 `lib/api.ts`
   自动携带 `vaultpup_csrf` Cookie 与 `X-CSRF-Token` 头，不要新增裸 `fetch` 写请求。
6. 在 `tests/test_<feature>.py` 用 `TestClient` 覆盖成功、参数错误、未授权/未登录、404 等路径。
   路由单测常用：
   ```python
   app = FastAPI()
   app.include_router(router)
   app.dependency_overrides[require_user] = lambda: "tester"
   ```
   若要验证 CSRF，使用 `vaultpup.web.app.app` 与登录后的 Cookie/Header（参考 `tests/test_csrf.py`）。
7. 行为或接口有变化时同步更新 `manual/api.md`；涉及设计取舍再更新对应 `docs/`，不要把计划写成已实现。

### 4.2 新增仓储方法

- 放在 `src/vaultpup/db/` 下对应模块：基础消息/媒体用 `repository.py`，整理功能用 `org_repo.py`，
  提醒/分享/自定义表情各自模块。
- 每个公开函数只开一个 `session_scope()`，不要在仓储内部再嵌套 `session_scope`；一次请求需要原子性时，
  把多步操作合并进同一个仓储函数或同一个事务。
- 使用 SQLAlchemy 2.0 `select()`；列表查询需要媒体时加 `selectinload(Message.media)`；排序/分页要稳定
  （常用 `date desc, id desc` 或 `id desc` + cursor）。
- 事务内不做网络/磁盘大 IO；媒体下载、缩略图、转码在 worker 中执行。
- 返回 ORM 对象或普通 dict 均可，但序列化统一留给 `web/serialize.py`；异常用 `ValueError` /
  `LookupError` 表达业务错误，由路由映射状态码。
- 新增查询逻辑必须配 `tests/test_<domain>.py`（仓储级测试直接调用函数；路由级测试用 TestClient）。

### 4.3 新增模型与迁移

1. 先改 `src/vaultpup/db/models.py`（唯一事实来源），再同步 `src/vaultpup/db/schema.sql` 的参考 DDL。
2. 生成迁移并按仓库约定重命名/编号（当前 head 是 `0009`）。autogenerate 需要先有一个已升级到
   head 的数据库，否则会把整库当成新表：
   ```bash
   export VAULTPUP_DATA_DIR=/tmp/vaultpup-migrate
   export PYTHONPATH=src
   .venv/bin/alembic upgrade head
   .venv/bin/alembic revision --autogenerate --rev-id 0010 -m "describe change"
   ```
   文件放在 `alembic/versions/0010_<slug>.py`，人工审阅 `upgrade()` / `downgrade()`，确认
   `revision` / `down_revision` 串起来。
3. SQLite 的 ALTER 能力有限：改列/删列/加约束使用 `op.batch_alter_table(...)`（参考
   `0009_soft_delete.py`），不要写不可回滚的原生 SQL。
4. 如果新列要支持「有表、无 `alembic_version`」的旧库路径，在 `db/migrate.py` 的
   `_COLUMN_UPGRADES` 中登记列定义；新增类型时还要扩展 `_column_type_sql`。索引同理登记到
   `_ensure_indexes` 或迁移中。
5. FTS5 虚拟表/触发器不在 Alembic 里创建，由 `db/search.py` 的 `ensure_index` 统一管理。
6. `tests/test_alembic.py` 会从 `alembic.ini` 自动读取当前 head，无需手改常量；确保既有迁移测试通过：
   ```bash
   PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_alembic.py tests/test_migrate.py
   ```
7. 迁移只前进不回滚到旧结构；升级前先备份 `/data`（见 `manual/operations.md`）。`web/app.py` 的
   lifespan 启动时会自动 `upgrade`，但发布前仍应显式跑一次并观察日志。

### 4.4 新增 Bot 命令或内联菜单

1. 纯解析/格式化放在 `access/commands.py`：新增 `parse_admin_command` action、`CommandResult.keyboard` 或 formatter，不要在解析函数里发网络请求。
2. 命令鉴权与发送在 `ingest/bot_ingest.py::_handle_command`；新命令默认只允许管理员私聊，群聊忽略。所有私聊用户可用的只有明确列出的命令（如 `/id`）。
3. 内联回调在 `_on_callback`：先校验 `admin_tg_ids`，再解析 `approve:<id>`、`menu:<action>` 或 `job:retry:<id>`；回调数据保持短小稳定。
4. 命令菜单由 `sync_commands()` 通过 `setMyCommands` 同步：默认范围只放公开命令，管理员私聊 scope 放完整命令。管理员 Web 绑定后发送 `/start` 可刷新。
5. 新命令必须有纯解析测试 + 至少一个执行/格式化测试；涉及写操作要写 `audit_log`，不要在 bot 命令里绕过现有仓储/策略层。

## 5. 添加前端页面与共享组件

### 5.1 新增 Vue 页面

1. 在 `frontend/src/views/` 新建 `<Name>View.vue`，使用 `<script setup lang="ts">`，API 只从
   `../lib/api` 导入。
2. 在 `frontend/src/router/index.ts` 的 `AppLayout` children 中注册路由；公开页放外层并设置
   `meta: { public: true }`。路由守卫会检查 `api.me()` 的 `onboarded` 与登录状态。
3. 如需要全局入口，同步更新 `components/shell/AppRail.vue`（桌面图标栏）与移动端
   `components/SidebarNav.vue` 的导航项，并处理 `isActive` 匹配；聊天列表入口在
   `components/shell/ChatListPane.vue`；新图标加到 `components/ui/AppIcon.vue` 的 `paths`。
4. 所有用户可见文本走 `lib/i18n.ts` 的 `t("...")`，**同时补 zh 与 en**；不要硬编码中文/英文。
5. 页面状态优先复用共享组件：`PageHeader`、`AppButton`、`IconButton`、`EmptyState`、`ErrorState`、
   `ListSkeleton`、`InfoTip`、`AppIcon`；品牌只使用 `components/brand/`，不要在各页面画 logo。
   样式优先用 `style.css` 中已有的 `btn-*`、`card`、`chip`、`input`、`nav-item`、`workspace-*`、
   `list-row`、`data-table` 等类与 `--color-*` token，避免重复造按钮/卡片。
6. 注意移动端与可访问性：可点击元素用按钮/链接、图标按钮带 `aria-label`、加载态用 `aria-busy`、
   焦点样式依赖现有 `:focus-visible`。长列表沿用现有虚拟滚动/分页模式。
7. 字体与字号：界面使用自托管 `Inter Variable` + `Noto Sans SC Variable`（`main.ts` 引入 Fontsource CSS），
   字号使用 `text-micro/caption/compact/meta/body/heading/title`，不要新增零散 `text-[Npx]`；代码/ID 用 `font-mono`。
8. 外观设置通过 `lib/appearance.ts` 与服务端 `/api/appearance` 同步；自定义壁纸文件在 `/data/profile/wallpapers/`，
   新增外观项需同时补服务端字段、前端缓存/远端恢复与迁移逻辑。

### 5.2 新增 `ui/` 共享基础组件

- 只在**多个页面会复用**时新增到 `frontend/src/components/ui/`；先检查现有组件能否通过 props/slot 扩展。
- 保持无业务依赖：不直接调用 `api`，不耦合具体页面状态；props 用 TypeScript 类型 + `withDefaults`。
- 复用 `style.css` 的设计 token 与 Tailwind 组件类；需要新视觉变量时在 `:root` / `html[data-theme]`
  中成对补充深色与浅色值。
- 同步 `AppIcon`（若含图标）与 zh/en 文案（若含默认文案）；在至少一个真实页面中使用并验证移动端。
- 消息详情统一使用 `MessageDetail` 的 `variant`：`modal`（窄屏）、`page`（独立页）、`inspector`（≥1280px 右侧检查器）；不要复制第二套详情组件。
- 全局命令面板在 `components/CommandPalette.vue`，入口与 `Ctrl/Cmd+K` 在 `AppLayout.vue`；新增命令时同时考虑 zh/en、键盘可达与焦点返回。
- 动效优先使用 `style.css` 的 `motion-*` / duration token，只动 `transform`/`opacity`，必须支持 `prefers-reduced-motion`；不要引入持续动画库。
- 预览截图必须用合成 demo 数据（虚拟聊天/用户/媒体），禁止直接截真实 `/data`。

## 6. 测试策略

| 层级 | 位置 | 做法 |
|---|---|---|
| 纯函数/归一化 | `tests/test_normalize.py`、`test_link_parser.py` 等 | 无 IO，直接断言 `MessageData`、实体、转发来源 |
| 仓储/数据库 | `tests/test_org.py`、`test_messages_pagination.py`、`test_search.py` | `conftest.py` 为每个测试建独立临时 `VAULTPUP_DATA_DIR` 与全新 engine |
| 路由/HTTP | `tests/test_auth.py`、`test_csrf.py`、`test_share.py` | `TestClient`；受保护路由覆盖 `require_user` 或走真实登录 |
| 迁移 | `tests/test_alembic.py`、`test_migrate.py` | 全新库、旧库 stamp、补列/索引、幂等、保留数据 |
| 队列/媒体/Bot | `test_queue.py`、`test_pipeline.py`、`test_botapi_*` | `respx`/假 Bot/临时目录，不访问真实 Telegram |
| 端到端 | `e2e/smoke.py` | 临时数据 + headless Chromium，覆盖关键 UI 流程 |

约定：

- `pyproject.toml` 配置 `asyncio_mode = "auto"`，异步测试无需逐个加 marker；`testpaths = ["tests"]`。
- 测试必须可离线重复：不依赖真实 Bot Token、真实媒体文件或外部网络；需要网络响应用 `respx` 模拟。
- 修改 `db` 或迁移时，至少跑迁移测试 + 受影响仓储/路由测试；修改前端至少 `npm --prefix frontend run build`。
- 完成前按范围执行：`make test` → `make lint` → `make type` → `make build`；需要整体预检时 `make verify`。
  涉及浏览器流程再跑 `bash scripts/e2e-smoke.sh`。不要声称未执行的 Docker/Telegram 验证已通过。

## 7. 常见坑

### 7.1 单 Bot

- `accounts` 只为 Bot 保留一条身份行；`ingest/bot_ingest.py` 默认通过
  `repository.ensure_account("bot", 0)` 取账号。不要引入多账号/多 Bot 循环或个人号会话。
- 更换 Bot Token / `api_id` / `api_hash` 是“热重启 Bot API + 重建会话”，历史归档保留；同一时间仍只有一个 Bot。
- 不实现 MTProto / Telethon / 抓取 `t.me` 历史；所有来源都是用户主动转发给 Bot。

### 7.2 SQLite WAL 与并发

- `db/session.py` 已设置 `journal_mode=WAL`、`foreign_keys=ON`、`busy_timeout=5000`、连接 `timeout=30`。
- SQLite 只有一个写者：保持事务短小，不要嵌套 `session_scope`，不要在事务中下载媒体或调用 Telegram。
- WAL 会伴随 `-wal` / `-shm` 文件；统计/备份要一起考虑（`system_routes._db_bytes`、备份用 `VACUUM INTO`）。
- 除 `db/search.py` 的 FTS 适配外，不写原生 SQL；需要联表/预加载时用 `select` + `selectinload`。
- 测试里不要复用全局 engine；`tests/conftest.py` 会在每个测试后释放 engine，新增全局缓存时同步清理。

### 7.3 CSRF

- 写方法（`POST/PUT/PATCH/DELETE`）且路径以 `/api/` 开头时，必须同时有 `vaultpup_csrf` Cookie 与等值
  `X-CSRF-Token` 头；`/api/login`、`/api/setup`、`/api/setup/*` 豁免。
- 前端 `lib/api.ts` 会读取 Cookie、在 403 时刷新并重试；新增写请求不要绕开它。
- 新增公开接口时默认保持只读；公开写接口必须使用独立表/令牌、只写响应、最小 CSRF 路径豁免、限流与配额，并经专门安全测试（参考 `tests/test_collection.py`）。
- 手写 curl / 测试时记得先 `GET /api/me` 或 `/api/login` 拿到 Cookie，再带 Header（见 `tests/test_csrf.py`）。

### 7.4 迁移

- 不要修改已在真实环境执行过的迁移；新增变更用新 revision，并保持 `down_revision` 链完整。
- 修改模型后同步 `schema.sql`、迁移、必要时 `_COLUMN_UPGRADES`；`tests/test_alembic.py` 会自动读取当前 head。
- SQLite 用 `batch_alter_table`；迁移前备份，迁移不做数据破坏性操作；生产升级只前进，回退靠备份。
- 启动时自动升级失败只记录警告；发布/排障时仍要显式看 `alembic_upgrade_*` 日志并跑 `vaultpup db check`。

### 7.5 不要重新引入 Web Push

`0007_drop_web_push` 已删除 `push_subscriptions` 表及相关设置/密钥。当前通知路径是：

- 新消息回执/提醒：Bot 给管理员发消息（`notify_admin_on_ingest`、`runtime.reminder_tick`）；
- 页面实时更新：单进程 WebSocket（`web/ws.py`）。

不要恢复浏览器推送订阅、VAPID 密钥或 Service Worker 推送逻辑；PWA 的 Service Worker 只做静态缓存
与导航回退。

### 7.6 维护模式

- `web/maintenance.py` 使用**进程内**标志：维护期间 `/healthz` 仍返回 200，`/api/*` 与其他页面返回 503
  （避免容器被中途重启）。
- 设置页恢复备份会进入维护模式、停止 ingest/worker/bot-api，成功后要求**重启容器**；失败会退出维护模式
  并尝试恢复后台任务。
- 命令行 `vaultpup backup restore` 必须先停止容器，避免恢复中的数据库被并发读写。
- 该标志不持久化，进程重启即清除；不要把它当跨进程/多副本锁。

## 8. 代码审查清单

**范围与契约**
- [ ] 改动只覆盖任务范围；没有顺手改版本号、截图、根 `README.md`、`CHANGELOG.md`（除非明确要求）。
- [ ] 新功能/限制与 `docs/` 的状态标记一致（已实现/计划/非目标），未把计划写成现状。
- [ ] 对外接口变化同步 `manual/api.md` 或相关 `manual/` 文档。

**后端**
- [ ] 路由保持薄；参数限幅、`ValueError`→400、`LookupError`→404、未登录→401/403。
- [ ] `/api/*` 写接口有 CSRF 覆盖；公开接口只读且不泄露内部字段。
- [ ] 仓储每个公开函数一个 `session_scope`，无嵌套事务，事务内无网络/大 IO；分页稳定。
- [ ] 新模型有模型 + `schema.sql` + Alembic 迁移 + 旧库补列（如需）+ `_HEAD` 更新。
- [ ] 后台任务异常被捕获并记录，不导致进程退出；单 Bot / 单写者假设未被破坏。
- [ ] 日志不打印 token、api_hash、密码、代理凭据等机密。

**前端**
- [ ] 通过 `lib/api.ts` 调用后端（含 CSRF）；错误、加载、空状态可展示。
- [ ] 复用 `components/ui/` 与 `style.css` 既有类/token；没有重复按钮、卡片或新主题硬编码。
- [ ] zh/en 文案齐全；图标按钮有可访问名称；键盘焦点与移动端可用。
- [ ] `npm --prefix frontend run build` 通过。

**测试与验证**
- [ ] 新逻辑有成功、边界、失败路径测试；数据库/迁移改动跑过迁移与仓储测试。
- [ ] `make test`、`make lint`、`make type` 通过；前端改动跑了构建。
- [ ] 需要时跑 `make verify` / `bash scripts/e2e-smoke.sh`；未执行的实机验证明确标注未验证。
