# 12 · Bot 能力边界与支持矩阵

> 本文件是「纯 Bot 身份」的**能力事实源**。其它文档涉及支持的更新/消息类型时，以本表为准。
> 状态图例：**已实现** / **计划**（文中「待实现（设计已定）」同义）/ **忽略**（不入库业务字段，仅按需保留 `raw_json`）/
> **非目标**（Bot 不可行或明确不做）。

## 1. 原则

1. **仅 Bot 身份**：不接入个人账号、不保存用户会话；不使用 MTProto/Telethon。
2. **只归档 Bot 能收到的内容**：用户主动转发/直发给 bot；不支持任意 `t.me` 链接与历史同步。
3. **能存的尽量存原件**：媒体走 Local Bot API 本地 `file_path`；文本保留实体。
4. **忽略项也保留原始 JSON**（计划）：便于未来启用；当前 `raw_json` 可能为空。
5. **删除不可追踪**：普通 Bot 不接收删除事件，`is_deleted` 仅用于本地/管理员操作，不代表 Telegram 侧删除。

## 2. 更新类型（Updates）

| 更新 | Bot 可得性 | 设计决策 | 状态 |
|---|---|---|---|
| `message` | 有 | 归档（私聊/群/频道） | 已实现 |
| `channel_post` | 需 bot 为频道管理员 | 归档 | 已实现 |
| `edited_message` | 有 | 更新 text/caption/entities/`edit_date`；修订历史可选 | 已实现（基础） |
| `edited_channel_post` | 需管理员 | 同上 | 已实现（基础） |
| `message_reaction` / `message_reaction_count` | 部分场景（如频道/群管理员） | **忽略**（保留 raw，后续可只读展示） | 忽略 |
| `poll` / `poll_answer` | 有 | 消息内 poll 入 raw；回答不归档 | 忽略 |
| `my_chat_member` / `chat_member` / `chat_join_request` | 有 | 仅用于访问辅助/审计，不入消息流 | 待实现（访问） |
| `callback_query` | 有 | 管理员内联审批 `approve/deny` 回调 | 已实现 |
| `inline_query` | 有 | 未使用 | 忽略 |
| `business_connection` / `business_message` / `deleted_business_messages` | 需 Business 绑定 | 复杂度高 | 非目标 |
| `purchased_paid_media` | 有（付费场景） | 不做 | 非目标 |
| `chat_boost` / `removed_chat_boost` | 有 | 忽略 | 忽略 |
| `chat_shared` / `users_shared` / `write_access_allowed` / `proximity_alert_triggered` | 有 | 忽略 | 忽略 |

## 3. 消息内容类型

| 类型 / 字段 | 设计决策 | 状态 |
|---|---|---|
| 文本 + `entities` | 归档并按白名单渲染 | 已实现（RichText） |
| `caption` + `caption_entities` | 与文本同规则渲染 | 已实现（RichText） |
| `photo` | 原图（最大尺寸）+ 缩略图 | 已实现 |
| `video` / `animation` / `video_note` | 原件 + 封面 | 已实现 |
| `audio` / `voice` | 原件；可选元数据（不转写） | 已实现（下载） |
| `document` | 原件 + 文件名/MIME | 已实现 |
| 贴纸 `static` / `animated` / `video(tgs)` | WebP / WebM / TGS→WebP | 已实现 |
| `media_group`（相册） | 合并为**一条**多媒体消息（0.8s 聚合，见 §5） | 已实现（基础） |
| `poll` | 不入消息流，保留 raw | 忽略 |
| `location` / `venue` / `contact` / `dice` | 不入消息流，保留 raw | 忽略 |
| `game` / `invoice` / `successful_payment` | 非归档目标 | 忽略 |
| `story` / `paid_media` | 不可靠/需付费，媒体不落地 | 非目标 |
| 服务消息（pinned、migrate、成员变动、论坛事件等） | 丢弃（无正文/媒体的空消息已跳过） | 忽略 |
| `link_preview` | 不抓取外链内容 | 忽略 |
| `reply_to_message` / `quote` | 归档关联与引用文本（见 §5） | 已入库；UI 显示回复徽标/引用块，支持跳转 |
| `message_thread_id` / `is_topic_message` | 归档主题/线程归属 | 已入库；UI 显示主题徽标并支持按主题过滤 |
| 自定义 emoji（`custom_emoji` 实体） | `getCustomEmojiStickers` 下载并按贴纸渲染 | 已实现（下载/缓存/`/api/custom-emoji/{id}`） |

## 4. 文本实体（entities / caption_entities）

白名单渲染，未知类型降级为纯文本；**禁止原始 HTML 注入**。

| 实体 | 渲染 |
|---|---|
| `bold` / `italic` / `underline` / `strikethrough` | 对应样式 |
| `spoiler` | 与媒体一致的「点击显示」遮罩（文本级） |
| `code` / `pre` | 等宽；`pre` 支持语言标注 |
| `blockquote` / `expandable_blockquote` | 引用块（可折叠） |
| `text_link` | `<a rel="noopener noreferrer">` |
| `text_mention` | 提及用户（无用户名也可显示） |
| `custom_emoji` | 映射 `custom_emoji_id` → 本地贴纸 |
| `mention` / `hashtag` / `cashtag` / `url` / `email` / `phone_number` / `bot_command` | 文本高亮/链接化 |
| 其他未知类型 | 原样文本 |

> `RichText` 已按白名单渲染并支持文本 spoiler 揭示；`custom_emoji` 使用 `/api/custom-emoji/{id}` 渲染，
> 加载失败回退原 emoji 字符。

## 5. 线程、引用与相册

| 能力 | 设计 | 状态 |
|---|---|---|
| 回复关系 `reply_to_message_id` | 存字段；UI 显示被回复摘要并可跳转 | 已实现 |
| 引用 `quote`（文本/偏移） | 存 `quote_text`；UI 以引用块显示 | 已实现 |
| 论坛主题 `message_thread_id` / `is_topic_message` | 存字段；按主题过滤浏览 | 已实现 |
| 相册 `media_group_id` | 0.8s 聚合窗口；取首条 caption/entities；按 `message_id` 排序；单次 `upsert` 多 media；任一项失败不影响其余 | 已实现（基础） |
| 转发来源 | `forward_origin` 四类归一化 | 已实现 |

> 相册实现注意：Telegram 对每条相册项分别推送 update；需按 `media_group_id` 缓冲合并，并保证重复/编辑 update 幂等。

## 6. 编辑与删除

| 能力 | Bot 可得性 | 决策 | 状态 |
|---|---|---|---|
| 编辑（文本/caption/实体） | 有（`edited_*`） | 更新对应字段与 `edit_date`；`message_revisions` 保存历史 | 已实现 |
| 编辑（媒体替换） | Telegram 不允许替换已发送媒体 | 不处理 | 非目标 |
| 删除（普通消息） | **无删除更新** | 不追踪；`is_deleted` 仅本地/管理员操作 | 非目标 |
| 删除（Business） | `deleted_business_messages` | 不做 | 非目标 |
| 反应 | 部分场景可收 | 忽略（保留 raw） | 忽略 |

## 7. 管理员、访问与频道前提

| 项 | 设计 | 状态 |
|---|---|---|
| 管理员 Telegram 身份 | `/access` 页绑定 `admin_tg_id`；`/start` 确认；入库时管理员自动放行 | 已实现（绑定 + 鉴权） |
| 频道归档 | **bot 必须是频道管理员**，否则收不到 `channel_post` | 已文档化 |
| 群归档 | 受「隐私模式」影响：默认只收命令/提及/回复；需归档全部消息应关闭隐私模式或设为管理员 | 已文档化 |
| 白名单 | 按 `kind + tg_id` 放行；也可按 `username`（大小写不敏感）匹配；未知来源进待审批 | 已实现 |
| 命令 | `/allow /deny /pending /rules /mode`；仅 `admin_tg_id` 可用 | 已实现 |
| 内联审批 | 通知管理员并给 `[允许][拒绝]` 按钮 | 已实现 |
| 防滥用 | 每发送者/每聊天每分钟入库上限（`ingest_rate_per_min`，默认 30）+ 超限丢弃并审计 | 已实现 |

### 7.1 Web 写操作 CSRF（已实现）

Web 会话除 `HttpOnly` Cookie 外，还需 CSRF 防护：服务端下发 Cookie `vaultpup_csrf`，所有写操作
（`POST/PUT/PATCH/DELETE`）携带请求头 `X-CSRF-Token: <token>`；`GET/HEAD` 免校验，
`/api/login` 与 `/api/setup/*` 豁免。详见 `manual/api.md`。

## 8. 文件大小、速率与可靠性

| 项 | 事实 / 设计 | 状态 |
|---|---|---|
| Bot API 文件上限 | Telegram 云：下载 20MB / 上传 50MB | 事实 |
| Local Bot API 上限 | **下载/上传均至 2000MB**（不是“无上限”） | 事实 |
| 限流 | 全局约 30 msg/s；群内约 20 msg/min；超限返回 `429 retry_after` | 已实现（429 退避） |
| 429 处理 | 读取 `retry_after` 秒级退避；ingest 重试 + 入队任务按 `retry_after`/BACKOFF 重试 | 已实现 |
| 入库速率上限 | 每发送者/聊天每分钟上限（`ingest_rate_per_min`）+ 超限丢弃并审计 | 已实现 |
| 幂等 | `(account, chat, message_id)` 唯一；重复/编辑 update 不重复入库 | 已实现 |
| 下载失败 | 重试 + 退避；单文件失败不影响同批其它媒体 | 已实现 |
| Bot 连接方式 | 默认长轮询；可选 Webhook（需公网 HTTPS） | 长轮询已实现；Webhook 待实现 |

## 9. 明确非目标（不可行或不做）

- 任意 `t.me` 链接/聊天历史抓取（需个人账号，账号风险高）。
- Secret Chat、自毁/阅后即焚消息、ghost 模式。
- 原生 Story 更新与可靠落地。
- Business 账号消息、付费媒体。
- 多账号 / 多 Bot 并发（同一时间仅一个 Bot；可在设置中更换 Bot Token / API 凭据，历史归档保留）。
- 保存 Telegram 侧删除事件（普通 bot 收不到）。
- AI 摘要 / OCR / 语音转写（不实现、不调用第三方 LLM/识别服务）。

## 10. 文档映射

- 需求：`docs/01`（R05 相册、R12 编辑、R28 管理员绑定、NFR14 限流）。
- 契约/模块：`docs/04`（DTO 字段、相册聚合、编辑、429、webhook）。
- 存储：`docs/05`（reply/thread/quote、`message_revisions` 已实现）。
- UI：`docs/07`（实体白名单、文本 spoiler、引用/主题、相册网格）。
- 设置与访问：`docs/11`（`admin_tg_id`、频道前提、限流）。
- 手册：`manual/api.md`（CSRF、错误格式、真实/计划接口）、`manual/user-guide.md`（相册/编辑/删除限制、频道/群前提）。
