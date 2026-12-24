# 实机验证运行手册

> **当前状态声明**
>
> 本文档是**待执行**的实机验证清单，不代表相关能力已经通过验证。当前开发环境**没有 Docker、
> 没有真实 Telegram/Local Bot API 凭据**，因此 Docker 构建、真实 Telegram 收发、大文件、贴纸转码等
> 均**未在本环境实测**。
>
> 本地只能运行 `scripts/verify-local.sh` 做代码级预检；所有「实机」步骤必须在**有 Docker 且能访问
> Telegram 的机器**上执行，并按实际结果填写记录。**不要把未执行的步骤写成已通过。**

---

## 1. 本地预检（当前环境可执行）

### 1.1 前置条件

- 仓库根目录可访问。
- Python 3.12+；若需要跑测试，环境中需有 `pytest`、`pytest-asyncio`（以及项目运行依赖）。
- 可选：Node.js/npm（用于前端构建）。
- 本脚本不启动 uvicorn/bot-api 等长驻服务；除 `npm install` / `npm run build` 外不访问网络。

### 1.2 运行方式

```bash
# 默认使用 python3；若为本机虚拟环境，推荐显式指定
VAULTPUP_VENV=/path/to/venv bash scripts/verify-local.sh

# 或直接指定解释器（优先于 VAULTPUP_VENV）
VAULTPUP_PYTHON=/usr/bin/python3 bash scripts/verify-local.sh

# 只跑后端与关键文件/路由检查，跳过 npm install / npm run build
VAULTPUP_SKIP_FRONTEND=1 VAULTPUP_VENV=/path/to/venv bash scripts/verify-local.sh
```

脚本分段输出：`preflight` → `backend` → `frontend` → `summary`。

### 1.3 脚本实际检查项

| 阶段 | 检查 | 失败行为 |
|---|---|---|
| preflight | Python 可执行、版本可读取 | `[FAIL]`，退出非零 |
| preflight | `Dockerfile`、`deploy/supervisord.conf`、`docs/09-roadmap.md`、`docs/verification-runbook.md`、`manual/operations.md` 存在 | `[FAIL]`，退出非零 |
| preflight | 关键路由存在：`GET /healthz`、`POST /api/login`、`POST /api/setup/verify`、`/api/settings`、`/api/access`、`WS /ws` | `[FAIL]`，退出非零 |
| backend | `python -m compileall -q src tests` | `[FAIL]`，退出非零 |
| backend | `PYTHONPATH=src python -m pytest -q` | 无 pytest 时给出安装提示；测试失败退出非零 |
| frontend | `frontend/node_modules` 缺失时执行 `npm install --no-audit --no-fund` | 安装失败 `[FAIL]` |
| frontend | `npm run build` | 构建失败 `[FAIL]` |
| frontend | `frontend/dist/index.html` 存在 | `[FAIL]`，退出非零 |

### 1.4 判定标准

- `summary` 中 `failures: 0`，且退出码为 `0`。
- `VAULTPUP_SKIP_FRONTEND=1` 时只代表**本次跳过了前端构建**，仍会断言 `frontend/dist/index.html` 存在；
  这不等同于前端在实机上已验证。
- 该结果只证明**本地代码/测试/构建**通过，不证明 Docker、Telegram 联调通过。

---

## 2. 手动实机验证清单（需在有 Docker 的机器执行）

### 2.1 环境前置

- 已安装 Docker Engine 与 Docker Compose v2（`docker compose version` 可用）。
- 机器可访问 Telegram 网络；具备一个 bot token，以及自建 Local Bot API 所需的 `api_id` / `api_hash`。
- 建议准备：
  - 一个管理员 Telegram 账号（用于填写 `admin_tg_id`、接收内联审批与命令回复）；
  - 至少一个未知来源账号/群/频道（测试待审批）；
  - 测试素材：文本、图片、约 60–100MB 视频、相册多图、三类贴纸、带 spoiler 的媒体、可编辑消息。
- 从干净数据目录开始更可靠；若已有数据，先按 2.16 备份。**不要**把 `data/` 提交到版本库。

```bash
cp .env.example .env
# 仅按需调整非机密参数，例如 VAULTPUP_TZ；机密在 /setup 中填写
```

### 2.2 构建与启动

| 编号 | 操作 | 期望结果 |
|---|---|---|
| D1 | `docker compose config` | 配置解析成功，无语法/变量错误 |
| D2 | `docker compose build` | 镜像构建成功；bot-api、前端、运行镜像三阶段均完成 |
| D3 | `docker compose up -d` | 单容器 `vaultpup` 启动；`docker compose ps` 显示运行中/healthy |
| D4 | `docker compose logs -f vaultpup` | 可见 uvicorn 启动、数据库迁移/建表日志；无持续崩溃 |

注意：Dockerfile 默认固定 telegram-bot-api 提交 `5df614c91dab8662cfbb24a501ec89949fdcfebb`；可用 `BOT_API_REF` 覆盖。

### 2.3 健康检查

```bash
curl -fsS http://127.0.0.1:8080/healthz
```

| 阶段 | 期望 |
|---|---|
| 首次启动、尚未完成 `/setup` | `{"status":"ok","db":true,"worker":null,"bot_api_ok":null,"bot_api":false}`（无凭据时 bot-api 不启动属正常） |
| 完成 `/setup` 且凭据有效 | `status/db/worker/bot_api_ok` 正常；含 `worker_last_seen` 与 `disk{total,free}` |
| 数据库异常 | `db:false`，需排查挂载/权限/SQLite 文件状态 |

### 2.4 首启令牌与登录

| 编号 | 操作 | 期望结果 |
|---|---|---|
| S1 | `cat ./data/SETUP_TOKEN` 或 `docker logs` | 文件可读；引导期日志仅提示 `setup_token_ready` 与路径、不包含令牌值；完成后删除 |
| S2 | 浏览器打开 `http://<host>:8080/setup`，输入令牌并完成向导 | 引导成功；令牌文件被删除 |
| S3 | 访问 `/login`，用向导中设置的管理员用户名/密码登录 | 登录成功，进入聊天主界面 |
| S4 | 错误密码登录 | 返回 401，不建立会话 |
| S5 | 同一 IP/用户名连续错误 6 次 | 第 6 次返回 429；成功登录后计数清零 |

### 2.5 Bot 凭据变更与 Local Bot API 热重启

| 编号 | 操作 | 期望结果 |
|---|---|---|
| B1 | 记录容器启动时间：`docker inspect -f '{{.State.StartedAt}}' vaultpup` | 作为后续对比基线 |
| B2 | 在设置页 Telegram Tab 修改/重新保存 bot token、`api_id`、`api_hash` | 保存成功，界面无 500 |
| B3 | 查看 `docker compose logs`；失败时看 `/data/logs/bot-api.log` 与设置页错误 | 出现 `bot_api_started`/`bot_api_exited`；bot 会话重新建立 |
| B8 | 模拟 bot-api 意外退出 | 应用按 5–60s 退避自动重启；凭据/格式错误不重启 |
| B9 | `vaultpup db check` | `integrity_check: ok`、foreign_key_check 0 issue |
| B10 | `bash scripts/e2e-smoke.sh --timeout 30` | 登录/消息流/搜索筛选/批量删除撤销/回收站/移动/PWA smoke 通过 |
| B11 | `bash scripts/visual-regression.sh --timeout 45` | 30 个固定场景像素（含整理分享/公开收集页）+ ARIA 树通过；8 项键盘/焦点检查通过 |
| B4 | 再次 `curl /healthz` | `bot_api:true` |
| B5 | 再次读取容器 `StartedAt` | **与 B1 相同**，说明只热重启 bot-api 子进程，未重启容器 |
| B6 | 改坏凭据后保存 | 保存请求可返回错误或以 `bot_api:false` 体现；修复后恢复，不应导致容器崩溃循环 |
| B7 | 更换为另一个 Bot Token 并保存 | bot-api 热重启；**历史归档仍可见可播放**，未被清空 |
| B8 | 用新 Bot 转发/直发新消息 | 新消息由新 Bot 接收并归档；旧 Bot 不再接收，符合“同一时间仅一个 Bot” |

### 2.6 消息与媒体归档

| 编号 | 操作 | 期望结果 |
|---|---|---|
| M1 | 向 bot 转发纯文本 | 聊天页出现该消息，来源/转发信息正确 |
| M2 | 转发图片 | 图片入库并可显示；缩略图可选加载 |
| M3 | 转发**大于 50MB** 的视频（例如 60–100MB） | 仍能归档/播放；日志显示走 Local Bot API 本地文件路径，而非云 Bot API 20MB 限制 |
| M4 | 转发接近 **2000MB** 上限的大文件 | Local Bot API 允许范围内可处理；超过 2000MB 不保证成功，应给出失败/任务错误而非静默丢数据 |
| M5 | 在设置中设置 `max_file_size_mb` 并转发超限文件 | 超限文件按实现被拒绝/标记失败；`0` 表示不额外限制（仍受 2000MB 约束） |

说明：**2000MB 不是“无限大”**。云 Bot API 下载上限约 20MB；本项目的目标上限取决于 Local Bot API（约 2000MB）。

### 2.7 相册合并

| 编号 | 操作 | 期望结果 |
|---|---|---|
| A1 | 一次转发 3–5 张图片/视频（同一 `media_group`） | 约 0.8s 聚合后，聊天页显示为**一条**多媒体消息，而非多条独立消息 |
| A2 | 相册带 caption | caption 取首条；媒体顺序合理 |
| A3 | 编辑相册首条的 caption | 聚合消息同步更新，不产生重复消息 |

### 2.8 编辑同步

| 编号 | 操作 | 期望结果 |
|---|---|---|
| E1 | 转发一条文本后，在 Telegram 中编辑该消息 | 本地对应消息文本更新，`edit_date` 更新，消息数量不增加 |
| E2 | 编辑带 caption 的媒体消息 | caption/entities 更新，不新建媒体副本 |
| E3 | 多次连续编辑 | 最终状态正确，无重复入库 |

### 2.9 三类贴纸

| 编号 | 操作 | 期望结果 |
|---|---|---|
| K1 | 转发静态贴纸（WebP） | 正常显示 |
| K2 | 转发视频贴纸（WebM） | 正常显示；按设置可转码/透出 |
| K3 | 转发动画贴纸（TGS） | 经 rlottie 渲染为 WebP/GIF（默认 WebP）后显示；失败时应有降级/日志，不应导致服务崩溃 |

检查 `/data/media/stickers/` 是否产生对应文件；若 TGS 不显示，查看转码日志与 rlottie 依赖。

### 2.10 防剧透（spoiler）

| 编号 | 操作 | 期望结果 |
|---|---|---|
| P1 | 转发带 spoiler 的图片/视频 | 默认模糊遮罩；点击/键盘操作后显示 |
| P2 | 发送带 spoiler 的文本实体 | 文本默认遮挡，点击/键盘揭示 |
| P3 | 非 spoiler 媒体 | 不应被错误遮挡 |

### 2.11 WebSocket 实时追加

| 编号 | 操作 | 期望结果 |
|---|---|---|
| W1 | 已登录浏览器打开聊天页，观察 `/ws` 连接 | 连接成功；未登录/未完成引导时按实现被拒绝 |
| W2 | 在 Telegram 转发新消息，不刷新页面 | 新消息实时追加，来源/媒体显示正确 |
| W3 | 短暂断网后恢复 | 页面可恢复或刷新后仍能获取已入库消息；不出现重复消息 |

> 当前为**单 uvicorn 进程内**广播；不要据此推断多进程/多副本场景已支持。

### 2.12 任务页与失败重试

| 编号 | 操作 | 期望结果 |
|---|---|---|
| J1 | 打开 `/jobs` | 能看到任务列表与统计 |
| J2 | 制造一次可恢复的失败（例如下载阶段临时不可达） | 任务进入失败状态，`last_error` 可查看 |
| J3 | 点击失败任务「重试」或调用 `POST /api/jobs/{id}/retry` | 任务重新入队并最终成功；不产生重复消息/媒体 |
| J4 | 重试不存在的任务 | 返回 404，不崩溃 |

### 2.13 访问控制与未知来源审批

先在 `/access` 设置 `admin_tg_id`，并让管理员给 bot 发送 `/start` 完成确认。

| 编号 | 操作 | 期望结果 |
|---|---|---|
| C1 | 访问模式设为 `allowlist`，用**未授权**账号/群/频道向 bot 转发消息 | 内容不直接入库；进入待审批列表 |
| C2 | 打开 `/access` 待审批页 | 能看到该来源（类型、ID/用户名、标题、时间等） |
| C3 | 管理员收到 bot 内联按钮 `[允许] [拒绝]`，分别测试 | 点击后待审批状态更新；允许后来源可入库，拒绝后继续拦截 |
| C4 | 发送 `/pending` | 返回待审批摘要 |
| C5 | 发送 `/allow @user`、`/allow <chat_id>`、`/deny ...` | 规则写入并生效；审计可见 |
| C6 | 发送 `/rules`、`/mode personal|allowlist|open` | 查看规则/切换模式成功；非法参数有提示 |
| C7 | 非管理员账号发送上述命令 | 被拒绝，不写入规则/设置 |
| C8 | 访问模式 `personal` 仅管理员可入库；`open` 全部放行 | 与配置一致；`open` 风险需明确告知 |

### 2.14 CSRF（双提交 Cookie）

写操作（`POST/PUT/PATCH/DELETE` 且路径以 `/api/` 开头）必须同时带 `vaultpup_csrf` Cookie 与等值
`X-CSRF-Token` 头；`/api/login` 与 `/api/setup/*` 豁免。示例：

```bash
BASE=http://127.0.0.1:8080
JAR=/tmp/vaultpup-csrf.jar

# 1) 登录（登录接口豁免 CSRF），建立会话并获取 vaultpup_csrf Cookie
curl -sS -c "$JAR" -b "$JAR" \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<password>"}' \
  "$BASE/api/login"

# 2) 触发一次安全请求，确保已下发 CSRF Cookie
curl -sS -c "$JAR" -b "$JAR" "$BASE/api/me" >/dev/null

# 3) 提取 token
TOKEN=$(awk '$6=="vaultpup_csrf"{print $7}' "$JAR")

# 4) 无 CSRF 头的写操作 -> 期望 403
curl -sS -o /dev/null -w '%{http_code}\n' -b "$JAR" \
  -H 'Content-Type: application/json' -X PUT \
  -d '{"language":"zh"}' "$BASE/api/settings"

# 5) 带正确 CSRF 头 -> 期望 200
curl -sS -o /dev/null -w '%{http_code}\n' -b "$JAR" \
  -H "X-CSRF-Token: $TOKEN" \
  -H 'Content-Type: application/json' -X PUT \
  -d '{"language":"zh"}' "$BASE/api/settings"
```

| 编号 | 期望结果 |
|---|---|
| X1 | 无 Cookie 或无 `X-CSRF-Token` 的写操作返回 403 |
| X2 | Cookie 与头不一致返回 403 |
| X3 | 两者一致且会话有效返回 200/正常业务结果 |
| X4 | 登录、`/api/setup/*` 不被 CSRF 拦截 |
| X5 | 响应在缺少 Cookie 时下发新的 `vaultpup_csrf`，便于已有会话补发 |

### 2.15 重启后持久化

| 编号 | 操作 | 期望结果 |
|---|---|---|
| R1 | `docker compose restart vaultpup` | 容器重启成功，无需重新构建 |
| R2 | 重启后访问 `/login` 并登录 | 管理员账号/密码仍有效（数据在 `/data`） |
| R3 | 检查设置、访问模式、白名单/规则、`admin_tg_id` | 保持重启前状态 |
| R4 | 检查已归档文本/媒体/相册/贴纸 | 仍可见、可播放 |
| R5 | 检查任务列表 | 历史任务仍在；未完成任务按队列语义恢复/可重试 |
| R6 | 检查 `./data/SETUP_TOKEN` | 已完成引导后不应重新要求初始化 |
| R7 | 检查 `./data/encryption.key` | 仍存在；丢失将无法解密已存机密 |

### 2.16 搜索 / 整理 / 导出 / 备份

| 编号 | 操作 | 期望结果 |
|---|---|---|
| Q1 | 归档含中英文的消息后调用 `GET /api/search?q=...` | 命中；中文子串可搜；无结果时 `items: []` |
| Q2 | 前端 `/search` 输入关键词并切换类型/加载更多 | 防抖、过滤、`next_offset` 追加、关键词高亮；点击可打开详情 |
| O1 | 带 `X-CSRF-Token` 测试 `/api/tags`、`/api/messages/{id}/favorite|tags|note` | 创建/切换/覆盖成功；详情返回 tags/is_favorite/note |
| O2 | 消息头部「详情」/搜索/Library 打开详情模态，编辑收藏/标签/备注/提醒/文件夹 | 保存成功并刷新来源列表 |
| O3 | `/library` 收藏/标签/文件夹/提醒/分享管理 Tab | 列表正确；`GET /api/tags|folders/{id}/messages` 命中 |
| O4 | 文件夹重命名/移动到父文件夹（含根）、删除 | 列表刷新；自引用/后代环被拒绝；删除后清空选择 |
| O5 | 分享管理 Tab 撤销分享 | 公开链接随即 404 |
| O6 | 编辑已归档消息 | 详情显示编辑历史；不产生重复消息 |
| O7 | 规则搜索/动作/范围筛选、全选批量删除 | 列表即时过滤；批量删除生效 |
| O8 | 搜索页保存搜索、筛选日期/发送者/标签/文件夹/媒体、重载后点击 | 过滤条件完整恢复；同名报错；编辑/删除生效 |
| O9 | 消息流/搜索/整理跨页面批量收藏/标签/文件夹/导出/删除 | 选择状态跨页面保持；删除后 8 秒可撤销；导出 JSON/ZIP 可打开 |
| E1 | `vaultpup db export --json/--html/--package` | JSON/HTML 存在且转义；ZIP 含 export.json/html、media/ 与 manifest，缺失媒体有计数 |
| E2 | `vaultpup backup create` → `restore --target <tmp>` | SQLite 归档含 db/media/key/manifest；恢复后 DB 可打开、媒体存在 |
| E3 | `vaultpup media gc --orphans --dry-run` | 仅打印孤儿候选，不删除；去掉 dry-run 后只删无引用 blob |
| E4 | `vaultpup db export --stickers s.zip [--gif]` | 仅 ready 贴纸；GIF 失败回退原文件并在 manifest 计数 |
| E5 | `db export --json` → 新数据卷 `db import --json` | 消息/标签/收藏/备注恢复；重复导入幂等 |
| E6 | `db export --package` → `db import --package` | 媒体 blob/缩略图恢复；恶意 zip 成员被拒绝 |

### 2.17 提醒与分享

| 编号 | 操作 | 期望结果 |
|---|---|---|
| M1 | 详情模态设置未来提醒 → `/library` 提醒 Tab | 列表出现；可删除 |
| M2 | 等到提醒时间（或把时间设为近未来） | bot 私聊管理员收到提醒；`sent_at` 有值（无 admin/bot 则保持 pending） |
| H1 | `POST /api/share` 创建 message/folder 分享 | 返回高熵 token 与 expires_at |
| H2 | 无登录访问 `GET /api/public/share/{token}` | 只读返回 scope 消息；无效/过期/撤销 → 404 |
| H3 | 访问公开媒体 `.../media/{id}` | scope 内 200；越界/无 token 404 |
| H4 | 消息详情/文件夹创建分享后访问 `/s/{token}` | 公开只读页正常；无效/过期/撤销显示空态；公开媒体可见 |
| H5 | 创建带密码分享 | 未带密码 401；输入正确密码后可读；媒体同 Cookie 可读 |
| H6 | 多次打开分享 | Library 的访问次数递增 |
| K1 | 本地会话菜单创建收集链接并打开 `/c/{token}` | 公开页仅显示收集表单；不显示会话内容/历史提交 |
| K2 | 公开页粘贴截图/文件或选择附件并提交 | 提交成功；本地会话追加左侧“收集”气泡与访客昵称/附件 |
| K3 | 收集链接设置密码 | 无密码/错误密码 401；正确密码可提交；仅写不读 |
| K4 | 暂停/恢复/撤销收集链接 | 暂停后公开页 404；恢复后可用；撤销后链接失效且已收内容保留 |
| K5 | 达到提交次数/总容量上限 | 元数据返回剩余配额；超限提交 410/413；删除收集消息或附件后配额回退 |
| K6 | 同线程再次创建收集链接 | 返回 400 提示先撤销；过期链接后可重新创建 |
| K7 | 收集页直接粘贴图片/文件 | 进入附件列表并复用数量/单文件大小校验；文本粘贴仍正常 |
| K8 | 构建镜像内执行 `vaultpup db upgrade`（全新数据目录） | 迁移至 `0022_local_message_origin`，收集相关表/列存在 |
| H5 | 访问控制开启“新消息 bot 通知”后转发一条消息 | 管理员 bot 私聊收到摘要；关闭后不发送 |

### 2.18 前端体验 / 自定义表情

| 编号 | 操作 | 期望结果 |
|---|---|---|
| U1 | 设置页切换 system/dark/light | 界面即时切换且刷新后保持；浅色可读 |
| U2 | 点击图片 | 灯箱打开；Esc/遮罩关闭；焦点恢复；视频仍内嵌 |
| U3 | 直接访问 `/message/{id}` | 详情页可用；不存在/无权限合理报错/空态 |
| U4 | 消息流滚动到底/点击加载更多 | vue-virtual-scroller 虚拟滚动 + cursor 增量、去重、WS 合并 |
| U5 | 会话列表「来源聊天」点击 | 进入 `/chat/{id}`；标题/条数正确；无标题回退 ID |
| U6 | 点击回复徽标 / 主题徽标 | 跳到被回复消息详情 / 按主题过滤；无归档回复给出提示 |
| U7 | 消息详情移入回收站 | 消息从列表/搜索/分享消失；/trash 可恢复或永久删除；Telegram 原消息不受影响 |
| U8 | 浏览器安装 PWA，断网后刷新 | 可安装；离线可打开 App Shell；数据接口失败有明确状态 |
| C1 | 转发含自定义 emoji 的消息 | `custom_emojis` 任务下载；RichText 显示图片；失败回退原字符 |
| C2 | 未就绪/不存在的 `/api/custom-emoji/{id}` | 404；成功后带长缓存头 |

### 2.19 应用内代理（实验性）

| 编号 | 操作 | 期望结果 |
|---|---|---|
| P1 | 设置页填写代理并点「测试代理」；再保存 | 测试显示代理链路可达；保存后 bot-api 热重启 |
| P2 | 查看 `/data/bot-api/proxychains.conf` | 0600；`proxy_dns` + ProxyList 正确；不应出现在日志 |
| P3 | bot-api 启动日志/`/api/settings/test` | 显示 proxy 已配置；Telegram 出站经代理可连通 |
| P4 | 代理不可用 | bot-api 无法连 Telegram；不应静默回退直连 |
| P5 | 清除代理 | bot-api 直连重启；proxychains 配置不再使用 |

> 该能力依赖 LD_PRELOAD，需真实 Telegram/代理实机验证；本环境仅验证解析/命令生成/缺依赖拒绝。

### 2.20 设置中心 / 环境导入

| 编号 | 操作 | 期望结果 |
|---|---|---|
| G1 | 设置页 Tab：账户/常规/Telegram/媒体/存储/备份/关于 | 可切换；表单保存成功 |
| G2 | 媒体：并发/磁盘配额/TTL/贴纸格式 | 保存后 worker 生效（磁盘满阻止新下载） |
| G3 | 存储：用量/来源占用/重复与孤儿报告/清理；备份：备份列表/立即备份/间隔与保留 | 数据刷新；备份文件生成；定时任务到期执行 |
| G4 | 设置导出/导入 | 仅非机密设置；导入 applied/skipped 合理 |
| G5 | 全新数据卷 + 完整 `VAULTPUP_BOT_TOKEN/API_ID/API_HASH/WEB_PASSWORD` 启动 | 跳过 `/setup`，可直接登录；不完整则回退向导 |

### 2.21 媒体并发 / 磁盘 / 清理

| 编号 | 操作 | 期望结果 |
|---|---|---|
| L1 | 批量转发多个媒体 | 下载/缩略图并发受配置限制，任务不重复 |
| L2 | `max_disk_mb` 设小值后继续转发 | 新下载被阻止标记 failed；已有文件不删除 |
| L3 | `media/tmp` 放入过期文件 | worker 周期清理超过 `tmp_ttl_hours` 的文件 |
| L4 | 转发无 Telegram thumbnail 的 PDF | 首页渲染为 WebP 缩略图；加密/损坏 PDF 降级不阻塞 |
| L5 | 重复转发同一 `file_unique_id` 媒体 | 复用已有 blob/缩略图，不重复下载 |
| L6 | 设置 ffmpeg 线程 / 请求 `/media/{id}?format=gif` | ffmpeg 使用配置；贴纸 GIF 生成/缓存 |


---

## 3. 期望结果与验收判定

一次完整的实机验证至少应满足：

- [ ] `docker compose config` / `build` / `up -d` 全部成功，容器稳定运行且 healthcheck 通过。
- [ ] `/setup` 令牌可用并在完成后删除；登录、登出正常。
- [ ] 修改 bot 凭据后 bot-api 热重启成功，且**容器未重启**。
- [ ] 文本、图片、视频（含 >50MB）可归档；理解并记录 2000MB 上限。
- [ ] 相册合并为一条消息；编辑同步且不重复入库。
- [ ] 静态/视频/动画三类贴纸可显示或按实现降级并记录日志。
- [ ] 媒体与文本 spoiler 默认遮挡、可揭示。
- [ ] WebSocket 实时追加正常。
- [ ] 任务页可查看/重试失败任务。
- [ ] 未知来源进入待审批；Web 审批、bot 内联按钮与 `/allow` 等命令均生效；审计可见。
- [ ] CSRF：无头 403、带头成功；登录与 setup 豁免。
- [ ] 重启后设置、白名单、消息、媒体、任务持久化。
- [ ] 更换 Bot Token / API 凭据后 bot-api 热重启，历史归档保留，新消息由新 Bot 接收。

建议记录格式：

| 日期 | 环境/版本 | 检查项 | 结果 | 证据（日志/截图位置） | 备注 |
|---|---|---|---|---|---|
| 待填 | Docker/OS/bot-api 版本 | 例：D2 build | 待填 | 待填 | 不填「通过」除非实际完成 |

> 截图仅在明确需要时生成并存放于约定位置；本手册不要求也不预置截图。

---

## 4. 常见失败排查

| 症状 | 可能原因 | 排查/处理 |
|---|---|---|
| `docker compose build` 失败于 bot-api | 固定提交拉取网络失败、编译依赖缺失、上游变更 | 检查网络/磁盘；查看失败阶段日志；可通过 `BOT_API_REF` 调整固定提交 |
| 容器反复重启 | 端口占用、`/data` 权限、启动异常 | `docker compose logs`；确认 8080 未被占用；检查挂载目录权限 |
| `/healthz` 中 `db:false` | 数据库路径/权限错误、SQLite 文件损坏 | 检查 `VAULTPUP_DATA_DIR`、`VAULTPUP_DB_PATH` 与 `/data/db` 权限；运行 `PRAGMA integrity_check` |
| `bot_api:false` | 未配置凭据、二进制缺失、api_id/hash 错误、端口 8081 占用、网络不通 | 完成 `/setup`；设置页「连接测试」看 bot-api 错误；查看 `/data/logs/bot-api.log` |
| 找不到 `SETUP_TOKEN` | 已完成引导（令牌已删除）、数据目录不对 | 检查 `./data/SETUP_TOKEN`；已完成则直接登录 |
| 大文件失败 | 未走 Local Bot API、超过 2000MB、磁盘不足 | 确认 `VAULTPUP_BOT_API_BASE=http://127.0.0.1:8081`、日志走本地 `file_path`；检查磁盘 |
| 相册被拆成多条 | 聚合窗口短于消息到达间隔、非同一 `media_group` | 重试一次；确认转发的是同一相册；查看 `GROUP_DELAY` 相关日志 |
| TGS 贴纸不显示 | rlottie 渲染失败/缺少依赖 | 查看转码日志；检查 `/data/media/stickers/`；记录失败样本 |
| WebSocket 不推送 | 未登录/未完成引导、反向代理未升级连接 | 直接访问 8080 验证；检查代理 WebSocket 配置；刷新后确认消息已入库 |
| 写操作 403 | 缺少/不匹配 CSRF Cookie 或头 | 按 2.14 重新获取 `vaultpup_csrf` 并带 `X-CSRF-Token` |
| SQLite 锁/繁忙 | 并发写、未使用 WAL/单写队列 | 确认 WAL；减少并发，必要时错峰重试 |

---

## 5. 限制与风险

- **未验证项**：Docker 镜像构建、Docker Compose 运行、真实 Telegram/Local Bot API
  收发、大文件、贴纸转码、WebSocket 跨代理、CSRF 在真实浏览器/代理下的行为，当前均**未在本环境实测**。
- **bot-api 版本**：默认固定 `BOT_API_REF=5df614c91dab8662cfbb24a501ec89949fdcfebb`；仍建议在 CI/实机构建中确认可用。
- **迁移/备份**：Alembic `0001/0002` 与启动桥接已实现；SQLite `backup create/restore` 已实现，数据库固定为 SQLite。
- **大文件上限**：Local Bot API 约 2000MB，不是无限；云 Bot API 限制更低。
- **并发模型**：worker 支持可配置下载/转码并发；WebSocket 为单进程内广播；多 worker/多副本行为未验证。
- **安全**：HTTPS 反向代理下 Secure Cookie 依赖正确的 `X-Forwarded-Proto`/代理配置；生产环境必须使用 HTTPS。
- **判定纪律**：本手册所有条目默认「待验证」；只有实际执行并保留日志/证据后才能标记为通过。
  **不要回填未执行的结果，也不要把本地 `scripts/verify-local.sh` 通过等同于实机通过。**
