# 01 · 需求规格

## 1. 背景与目标

用户在 Telegram 中经常遇到值得保存的内容（频道更新、群里的图片/视频/文件、有趣的贴纸），
但官方「收藏夹」不适合整理，手机端尤其不便。VaultPup 的目标是：

> 把**转发给 bot** 的内容完整、结构化地保存到**本地**，
> 并像聊天软件一样浏览、检索、整理（备忘录），且保留**来源与转发人**。

> **范围声明**：出于账号安全，本产品**仅使用 Bot 身份**，不接入、不保存任何个人账号（MTProto）会话；
> 因此不支持通过用户号抓取任意 `t.me` 链接或聊天历史。
>
> **实现状态**：本文含产品需求与路线图；某需求是否已落地，**以 [`docs/12`](12-bot-capability-matrix.md)
> 与 [`docs/09`](09-roadmap.md) 为准**。下文标注「计划」的条目为设计目标，尚未实现。

## 2. 角色与场景

| 角色 | 场景 |
|---|---|
| 个人用户 | 把消息转发给 bot，希望本地留存并可检索 |
| 整理者 | 把归档消息打标签、分文件夹、加备注（已实现），设提醒（已实现），形成知识库 |
| 运维者 | 单机 Docker 部署，关注数据安全、备份、资源占用 |

## 3. 功能需求（Rxx）

| 编号 | 需求 | 优先级 |
|---|---|---|
| R01 | 支持**转发/直发**内容给 bot 并接收归档 | P0 |
| R02 | ~~输入 `t.me` 链接抓取~~（**移出范围**：需个人账号，账号风险高） | — |
| R03 | ~~抓取指定聊天历史~~（**移出范围**：需个人账号） | — |
| R04 | 记录**文字**及格式实体（正文与 `caption_entities`；含粗体/链接/代码/引用/剧透/自定义 emoji） | P0 |
| R05 | 保存**图片**；相册 `media_group` 合并为**一条**多媒体消息，取最大分辨率 | P0 |
| R06 | 保存**视频 / 动画 / 视频消息**；经 Local Bot API 支持至 **2000MB** | P0 |
| R07 | 保存**语音 / 音频 / 文档** | P1 |
| R08 | 保存**贴纸/表情**：静态 WebP、动态 WebM、动画 TGS | P0 |
| R09 | 保存消息的**来源元数据**：来源聊天、发送者、转发来源类型与名称、原消息链接 | P0 |
| R10 | **本地聊天式展示**：时间线、气泡、媒体预览、来源徽标 | P0 |
| R11 | **全文搜索**（中英文、多词）：SQLite FTS5 trigram；不可用时回退 LIKE | P1 |
| R12 | 消息**编辑同步**（更新 text/caption/entities 与 `edit_date` + 修订历史）；**删除事件 Bot 收不到，不支持追踪** | P1 |
| R13 | **标签 / 文件夹 / 收藏 / 备注**：API + 消息详情模态 + `/library` 浏览 | P1 |
| R14 | **提醒**：归档条目设置时间，到期由 bot 通知管理员（详情/Library） | P2 |
| R15 | **媒体去重**（同文件多次出现只存一份，能多处引用） | P1 |
| R16 | **导出**：JSON / 只读 HTML / 媒体打包 ZIP | P2 |
| R17 | **只读分享链接**：令牌/可选密码/访问统计/公开读取/媒体 scope + 前端 `/s/{token}` 页 | P3 |
| R19 | 新消息**通知**：可选 bot 私聊回执 | P3 |
| R20 | 媒体**转 GIF / 贴纸包批量导出**（`db export --stickers [--gif]`） | P3 |
| R21 | **访问白名单**：按对话放行用户/频道/群组，未知来源进入**待审批** | P0 |
| R22 | **设置全部在应用界面配置**（bot 凭据、api 凭据、访问模式、媒体等），密钥加密入库 | P0 |
| R23 | **首次运行引导**：仅挂载 `/data`、无需环境变量即可完成初始化（一次性令牌保护） | P0 |
| R24 | **审计日志**：记录放行/拒绝/设置变更等管理操作 | P1 |
| R25 | 配置与密钥**持久化**：重启/升级容器后保持有效 | P0 |
| R26 | **中英双语 UI**：界面文案可切换中文/English，语言偏好持久化 | P0 |
| R27 | **防剧透**：媒体 spoiler 默认模糊并点击显示（含键盘可达）；文本 `spoiler` 实体同样可揭示 | P1 |
| R28 | **管理员 Telegram 身份绑定**：支持多个 `admin_tg_id`（逗号分隔），用于管理命令/提醒/审批鉴权 | P1 |
| R29 | **消息上下文**：归档并展示回复关系、引用与论坛主题；支持回复跳转/主题过滤 | P1 |
| R30 | **应用内代理**：设置 socks/http 代理，bot-api 的 Telegram 出站经 proxychains（实验性） | P2 |
| R31 | **保存搜索**：名称 + 查询词 + 类型/聊天过滤，一键恢复 | P2 |
| R32 | **批量操作**：收藏、加标签、加入文件夹、删除、导出选中消息 | P1 |
| R33 | **PWA/离线 Shell**：Manifest、安装、Service Worker 预缓存 | P2 |

> **Bot 约束**：同一时间仅运行一个 Bot；可在设置中更换 Bot Token / API 凭据（历史归档保留，新消息由新 Bot 接收）。
> 不做多账号 / 多 Bot 并发。

## 4. 非功能需求（NFRxx）

| 编号 | 需求 |
|---|---|
| NFR01 | **单镜像部署**：`docker compose up -d` 只运行一个容器（内含 Local Bot API Server、应用、转码依赖） |
| NFR02 | **数据本地化**：数据库与媒体文件默认全部在挂载卷 `/data` 内，无强制外部服务 |
| NFR03 | **数据库**：仅 SQLite（WAL），单套 SQLAlchemy 模型与 Alembic 迁移；不再支持/不测试其它数据库 |
| NFR04 | **可恢复**：进程崩溃、Telegram 限流（429 `retry_after`）、下载中断后可退避/重试 |
| NFR05 | **隐私/安全**：机密加密存储、Web 需登录、最小权限 |
| NFR06 | **资源可控**：可配置并发下载、单文件上限、磁盘配额告警 |
| NFR07 | **可观测**：结构化日志、健康检查、任务队列状态页 |
| NFR08 | **许可干净**：不将 GPLv3 上游代码复制进自有代码 |
| NFR09 | **跨架构**：镜像支持 amd64 / arm64 |
| NFR10 | **可测试**：核心逻辑有单元测试，媒体管线可离线测试 |
| NFR11 | **配置热更新**：设置界面修改凭据后无需重启容器即生效（Local Bot API 热重启） |
| NFR12 | **高品质 UI/UX**：Vue 3 SPA，实时更新、灯箱、主题、可访问性、虚拟滚动已实现 |
| NFR13 | **持久化**：设置/白名单/媒体均在 `/data`，容器重建不丢失；提供 SQLite 备份/恢复 |
| NFR14 | **Bot 限流感知**：处理 429 `retry_after` 与群内速率限制，避免放大失败 |

## 5. 范围边界（明确不做）

- 不实现**阅后即焚 / 自毁消息**的保存（Telegram API 条款 1.4 禁止「阻止自毁内容消失」）。
- 不抓取账号**无权访问**的私密聊天 / 私有群。
- 不实现「ghost 模式」、篡改已读/在线状态（条款 1.4 禁止）。
- 不将归档数据用于**训练 AI/ML 模型**（条款 1.5 禁止）。
- **不提供 AI 摘要、OCR、语音转写等功能**（非目标；不调用第三方 LLM/识别服务）。
- 不提供云端同步服务；一切以本地为准。
- **不追踪 Telegram 侧删除**：普通 Bot 不接收删除事件；`is_deleted` 仅用于本地/管理员操作。
- **非目标**：Secret Chat、原生 Story、Business 消息、付费媒体（详见 `docs/12`）。

## 6. 关键约束与冲突说明

| 冲突 | 结论 |
|---|---|
| 「转发归档」 vs 「抓任意链接/历史」 | 后者需 **MTProto 用户号**，账号封禁风险高 → **放弃**，仅保留 Bot 身份 |
| bot 默认 20MB 下载 / 50MB 上传 | 自建 **Local Bot API Server**（下载/上传均至 2000MB） |
| 「保存表情」 vs bot 消息类型 | 贴纸作为独立消息类型可被 bot 接收并下载，无冲突 |
| 「完全满足」 vs ToS | 阅后即焚等被条款禁止，**属于不可做项**，需向用户明示 |

## 7. 验收标准（节选）

- **R01/R05/R06**：向 bot 发送 150MB 视频，能在本地下载完整文件并可在 UI 播放。
- **R05**：发送 3 张相册，UI 显示为**一条**多媒体消息，顺序与 caption 正确。
- **R04**：含粗体/斜体/下划线/删除线/剧透/引用/代码/custom emoji 的消息渲染正确，剧透文本可点击揭示。
- **R08**：三类贴纸均能在聊天流中以动画/静态形式正确显示。
- **R09**：消息流与 `/message/{id}` 显示“来源聊天 / 转发来源 / 原消息链接”。
- **R10**：归档列表外观与 Telegram 聊天一致（气泡、时间、媒体网格、回复引用）。
- **R12**：编辑一条已归档消息，UI 文本更新且 `edit_date` 刷新，不产生重复消息。
- **R28**：未绑定/非管理员 Telegram 用户执行 `/allow` 被拒绝；绑定管理员可正常执行。
- **NFR01**：`docker compose up -d` 后 `docker compose ps` 仅一个服务容器。
- **NFR03**：SQLite（WAL）下迁移与读写正常；旧库启动时幂等补齐新增列/索引。
- **R21**：未知聊天首次触发进入待审批；管理员一键允许后开始归档并留审计。
- **R22/R23**：全新环境仅挂载 `/data`、使用默认 `.env`（不填机密），凭 `/setup` 令牌完成初始化并正常归档。
- **NFR11**：在设置界面修改 bot token/api 凭据后，无需重启容器即可生效。
- **NFR13**：重启/升级容器后设置、白名单保持有效；SQLite 备份可恢复。

## 8. 需求到模块映射（追溯）

| 需求 | 主要模块 |
|---|---|
| R01 | `ingest/bot_ingest.py`、`sync/` |
| R04/R09/R12/R29 | `ingest/normalize.py`、`db/models.py`、`web/`（实体/引用渲染） |
| R30 | `settings/proxy.py`、`settings/botapi_manager.py`、`web/settings_routes.py`、`frontend` |
| R05~R08/R15 | `media/downloader.py`、`media/dedup.py`、`media/stickers.py` |
| R10/R17 | `web/share_routes.py`、`db/share_repo.py`、`frontend/views/ShareView.vue` |
| R14 | `db/reminders.py`、`web/reminder_routes.py`、`runtime.py`、`frontend` |
| R11 | `db/search.py`、`web/search_routes.py`、`frontend/views/SearchView.vue` |
| R13 | `db/org_repo.py`、`web/org_routes.py`、`frontend`（MessageDetail/Library） |
| R16 | `export/exporter.py`、`export/backup.py`、`main.py` |
| R21/R24/R28 | `access/`、`ingest/*`（校验钩子）、`web/routes`（审批 UI）、`settings`（admin_tg_id） |
| NFR04/NFR14 | `sync/queue.py`、`sync/worker.py`（429/退避） |
| R22/R23/R25/NFR11 | `settings/`、`web/setup`、`deploy/`（应用托管 bot-api） |
| NFR01/NFR09 | `Dockerfile`（前端构建阶段）、`deploy/supervisord.conf` |
| NFR03 | `db/schema.sql`、`alembic/` |
| NFR12 | `frontend/`（Vue 3 + Vite + Tailwind + vue-virtual-scroller + TanStack Query/Reka UI/PWA） |
