# API 参考

> 状态说明：本文件只记录**当前已实现**的接口。未实现的设计端点统一列在
> [「计划接口」](#计划接口未实现) 一节，请勿按完成态使用。

- 基础路径：`/api`（媒体与 WebSocket 例外，见对应章节）
- 鉴权：登录后基于 `HttpOnly` + `SameSite=Lax` Cookie 会话（`vaultpup_session`）。
- **CSRF（已实现）**：登录/引导成功后服务端下发 Cookie `vaultpup_csrf`；所有写操作
  （`POST` / `PUT` / `PATCH` / `DELETE`）需携带请求头 `X-CSRF-Token: <token>`。
  `GET` / `HEAD` 免校验；`/api/login`、`/api/setup/*` 与公开收集提交 `/api/public/collect/*` 豁免。
- 响应：JSON；错误采用 FastAPI 默认格式 `{"detail": "..."}`（不是 `{"error": {...}}`）。
- 时间：ISO8601 UTC。
- 分页：消息列表支持 `limit` + `cursor` 并返回 `next_cursor`；搜索使用 `limit` + `offset` + `next_offset`。

## 1. 健康

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 存活检查；返回状态、DB、bot-api、worker 心跳与磁盘信息 |

```json
{"status":"ok","db":true,"bot_api":true,"bot_api_mode":"local","worker_last_seen":"...","disk":{"total":0,"free":0}}
```

> DB 不可用时返回 HTTP 503。

## 2. 引导与认证

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/setup/status` | 是否已完成引导 |
| POST | `/api/setup/verify` | 校验一次性令牌 `{"token":"..."}` |
| POST | `/api/setup/complete` | 提交管理员 + 凭据 + 访问模式，完成引导 |
| GET | `/setup` | 前端引导页（非 `/api`） |
| POST | `/api/login` | 登录 `{"username","password"}`，设置会话 Cookie |
| POST | `/api/logout` | 登出 |
| GET | `/api/me` | 当前登录与公开资料 `{onboarded, id, username, display_name, avatar_url, avatar_version, is_admin, timezone, mask_all_media}` |
| PATCH | `/api/me/profile` | 修改登录名/显示名（改登录名需 `current_password`），换发当前会话 |
| POST | `/api/me/password` | 修改密码 `{current_password, new_password, confirm_password}`，其他设备会话失效 |
| GET/PUT/DELETE | `/api/me/avatar` | 读取/上传（multipart `file`，≤5MB，JPEG/PNG/WebP）/移除头像 |
| GET/PUT | `/api/appearance` | 读取/更新壁纸模式、自定义壁纸 URL、模糊/透明度/蒙层/填充、强调色、密度 |
| GET/PUT | `/api/appearance/wallpaper` | 读取/上传当前自定义壁纸（≤1.5MB，JPEG/PNG/WebP/GIF，外部 URL/清除通过 PUT `/api/appearance`） |
| GET | `/api/appearance/wallpapers` | 已上传壁纸图库列表（含 active 标记） |
| GET/DELETE | `/api/appearance/wallpapers/{id}` | 读取/删除指定已上传壁纸 |
| POST | `/api/appearance/wallpapers/{id}/select` | 选择已上传壁纸为当前自定义壁纸 |

## 3. 设置与访问控制

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/settings` | 读取设置（机密掩码） |
| PUT | `/api/settings` | 更新明文设置（常规/媒体/备份/`public_base_url`/`allow_official_fallback` 等白名单键） |
| PUT | `/api/settings/secrets` | 更新机密（加密入库，触发 bot-api 热重启） |
| PUT | `/api/settings/proxy` | 设置代理 `{"url":"socks5://..."}`（加密、热重启；需 proxychains4） |
| DELETE | `/api/settings/proxy` | 清除代理并热重启 |
| POST | `/api/settings/proxy/test` | `{"url":"socks5://..."}` 保存前测试代理→Telegram |
| POST | `/api/settings/test` | 连接测试（bot/api、bot-api、proxy/proxychains；实际 `getMe` 验证 Telegram） |
| GET | `/api/settings/export` | 导出非机密设置 |
| POST | `/api/settings/import` | 导入非机密设置 |

新增明文设置：`source_download_concurrency`（单来源下载并发，1–16）、`security_retention_days`（安全观察保留天数，0=手动）。

`public_base_url` 为可选明文设置，仅接受 `http://` / `https://`，存储时去掉末尾斜杠；用于生成消息深链
`{public_base_url}/m/{id}`。未配置时前端可使用相对路径 `/m/{id}`，Bot 的 `/recent`、`/find` 不附加链接。
消息深链仍需登录，不是公开分享链接。

### 3.1 存储 / 备份 / 关于

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/overview` | 概览统计：今日/累计、存储、Bot、审批、任务、备份、最近消息、Top 来源 |
| GET | `/api/storage?sources_limit=` | 数据/媒体/备份占用、磁盘、配额与各来源占用 |
| GET | `/api/about` | 版本、许可证、Python/SQLite、DB 路径 |
| GET | `/api/backups` | 备份归档列表（含加密标记与最近成功/失败状态） |
| GET | `/api/storage/report?limit=` | 重复媒体、孤儿 blob、未引用缩略图报告 |
| POST | `/api/storage/gc` | `{dry_run,targets,confirm}` 扫描/清理无引用文件 |
| POST | `/api/backup/verify` | `{name, passphrase?}` 校验备份 |
| POST | `/api/backup/preflight` | `{name, passphrase?}` 恢复预检：完整性、冲突、磁盘、blockers |
| GET | `/api/backup/restore/status` | 恢复进度状态 |
| POST | `/api/backup` | `{passphrase?}` 创建普通/加密备份 |
| POST | `/api/backup/restore` | `{name, passphrase?}` 维护模式恢复；成功需重启容器 |
| GET | `/api/logs?source=&lines=&keyword=&level=` | 读取 uvicorn（`app` 别名）/bot-api/supervisord 最近日志，支持过滤 |
| GET | `/api/logs/download?source=&lines=&keyword=&level=` | 下载脱敏后的筛选日志 |

### 3.2 访问控制

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/access/mode` / `PUT` | 访问模式 `personal/allowlist/open` |
| GET | `/api/access/rules` | 规则列表；含 `display_name/avatar_kind/avatar_id` |
| POST | `/api/access/rules` | 新增规则 `{"kind","tg_id","action","scope","username","title"}` |
| POST | `/api/access/rules/from-message/{id}` | 将该消息来源聊天加入允许名单 |
| DELETE | `/api/access/rules/{id}` | 删除规则 |
| GET | `/api/access/pending` | 待审批列表 |
| POST | `/api/access/pending/{id}/approve` | 允许（仅对之后的新消息生效；Bot 无法回溯历史） |
| POST | `/api/access/pending/{id}/deny` | 拒绝 |
| GET | `/api/access/audit?q=&action=&actor=&category=&since=&until=&limit=&offset=` | 审计日志筛选/分页（分类与日期范围） |
| GET | `/api/access/audit/export?q=&action=&actor=` | 审计日志 CSV 导出（最多 5000 行） |

### 3.2.1 安全观察

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/security/events?status=&event_type=&q=&days=&limit=&offset=` | 最小元数据事件列表 + `summary` |
| GET | `/api/security/summary` | 来源/事件/风险汇总 |
| GET | `/api/security/events/export?...` | CSV 导出（最多 5000 行） |
| POST | `/api/security/events/{id}/ignore` | 标记忽略 |
| POST | `/api/security/events/{id}/allow` | 加入允许名单并标记已拉白 |
| POST | `/api/security/events/{id}/deny` | 加入拒绝名单并标记已拒绝 |
| DELETE | `/api/security/events/{id}` | 删除单条观察记录 |
| POST | `/api/security/events/clear?status=` | 清空（默认全部，`status=observed` 仅观察中） |

> 事件只保存来源、事件类型、命令名、媒体数量/大小、正文长度与哈希、风险标记；不保存正文/媒体/实体/原始 JSON。

### 3.3 保存搜索

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/saved-searches` | 列表 |
| POST | `/api/saved-searches` | `{name,query,filters:{type?,chat_id?}}` |
| PATCH | `/api/saved-searches/{id}` | 更新名称/查询/过滤 |
| DELETE | `/api/saved-searches/{id}` | 删除 |

## 4. 消息（列表）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/messages?limit=&cursor=&chat_id=&type=&thread_id=` | 消息列表（按 id 倒序；返回 `items` 与 `next_cursor`） |
| GET | `/api/chats?limit=` | 来源聊天聚合（`tg_chat_id/title/message_count/last_date`） |

- 列表支持 `limit`、`cursor`、`chat_id`、`type`（`content_type`）、`thread_id`；返回 `{"items": [...], "next_cursor": ...}`。
- 单条详情、收藏、标签、备注、文件夹与搜索见 4.1；本地删除见上方端点。

消息对象（实际字段）：

```json
{
  "id": 1024,
  "tg_chat_id": -1001234567890,
  "content_type": "photo",
  "text": null,
  "caption": "示例",
  "entities": [],
  "caption_entities": [],
  "media_group_id": null,
  "reply_to_message_id": null,
  "quote_text": null,
  "message_thread_id": null,
  "is_topic_message": false,
  "date": "2026-12-10T08:00:00+00:00",
  "sender_name": "Alice",
  "forward_kind": "channel",
  "forward_name": "Tech News",
  "message_link": "https://t.me/technews/88",
  "media": [
    {
      "id": 7,
      "kind": "photo",
      "status": "ready",
      "has_spoiler": true,
      "width": 1280,
      "height": 960,
      "duration": null,
      "mime": "image/jpeg",
      "has_thumb": true,
      "url": "/media/7",
      "thumb_url": "/media/7?thumb=1"
    }
  ]
}
```

### 4.1 搜索与整理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/search?q=&limit=&offset=&scope=&type=&chat_id=&date_from=&date_to=&sender=&tag_id=&folder_id=&has_media=` | 全文搜索 + 分页/过滤；`scope=all|source|local`（默认 `all`）控制是否合并本地会话消息；`q` 支持 `from:/type:/has:/before:/after:/tag:/folder:/chat:` 与引号；本地结果带 `kind=local_message` 与 `thread_id`/`thread_title`；返回 `next_offset` 与 `warnings` |
| GET | `/api/messages/{id}` | 消息详情 + `tags` / `is_favorite` / `note` / 本地编辑标记 |
| PATCH | `/api/messages/{id}/content` | `{text?, caption?}` 本地编辑正文/说明（保留原文与 revision） |
| POST | `/api/messages/{id}/revert` | 恢复本地编辑前的原文 |
| GET | `/api/messages/lookup?chat_id=&tg_id=` | 按 Telegram 消息定位本地 id（回复跳转） |
| GET | `/api/messages/{id}/revisions` | 编辑历史 |
| DELETE | `/api/messages/{id}` | 移入回收站（软删除） |
| POST | `/api/messages/{id}/restore` | 从回收站恢复 |
| DELETE | `/api/messages/{id}/purge` | 永久删除并清理媒体/分享 |
| GET | `/api/trash?limit=&offset=&q=` | 来源消息回收站列表（分页/关键词） |
| POST | `/api/messages/bulk/favorite` | `{ids,favorite}` 批量收藏/取消 |
| POST | `/api/messages/bulk/tags` | `{ids,tag}` 批量加标签 |
| POST | `/api/messages/bulk/folders` | `{ids,folder_id}` 批量加入文件夹 |
| POST | `/api/messages/bulk/delete` | `{ids}` 批量移入回收站 |
| POST | `/api/messages/bulk/export` | `{ids,format:json|html|package}` 下载选中导出 |
| POST | `/api/messages/{id}/tags` | 覆盖式设置标签 `{"tags":["科技","idea"]}` |
| POST | `/api/messages/{id}/favorite` | 切换收藏，返回 `{message_id,is_favorite}` |
| GET | `/api/favorites` | 收藏消息列表 |
| PUT | `/api/messages/{id}/note` | 设置备注 `{"body":"..."}`；空 body 删除备注 |
| GET | `/api/tags` / `POST` | 标签列表 / 创建 `{"name","color?"}` |
| GET | `/api/tags/{id}/messages?limit=` | 某标签下的消息 |
| GET | `/api/folders` / `POST` | 文件夹列表 / 创建 `{"name","parent_id?"}` |
| POST | `/api/folders/{id}/messages` | 加入文件夹 `{"message_ids":[1,2]}` |
| PATCH | `/api/folders/{id}` | 重命名/移动 `{"name","parent_id"}`（防环） |
| GET | `/api/folders/{id}/messages?limit=` | 某文件夹下的消息 |
| DELETE | `/api/folders/{id}` | 删除文件夹（子文件夹 parent 置空） |

> 显式查询参数优先于 `q` 中的操作符。无法识别的操作符/值会保留为普通关键词，并在响应的 `warnings` 中返回。
> 前端已提供 `/library`（收藏/标签/文件夹/提醒）与消息详情模态；搜索页、聊天内搜索与列表均可打开详情。
> 消息详情页同时支持 `/message/{id}` 与深链 `/m/{id}`，两者都受登录保护。
> 列表 `items` 为普通 message 字段；`tags/is_favorite/note` 仅由 `GET /api/messages/{id}` 返回。

### 4.2 提醒与分享

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/messages/{id}/reminder` | 设置提醒 `{"remind_at":"ISO8601"}` |
| GET | `/api/reminders?status=pending|sent|all&limit=` | 提醒列表（含消息摘要） |
| DELETE | `/api/reminders/{id}` | 删除提醒 |
| POST | `/api/share` | 创建分享 `{"scope_type":"message|folder","scope_id":1,"expires_in":3600}` |
| GET | `/api/share` | 分享列表（含状态、来源预览、来源可用性与汇总 `summary`） |
| DELETE | `/api/share/{token}` | 撤销分享 |
| GET | `/api/public/share/{token}` | **公开只读**：scope + messages（无效/过期/撤销→404） |
| GET | `/api/public/share/{token}/media/{media_id}?thumb=` | **公开只读**媒体；校验 token 与 scope |

> 提醒到期由 runtime 每 30s 检查，通过 bot 通知 `admin_tg_id`；无管理员/ bot 时保持 pending。
> `/s/{token}` 公开只读前端页已实现；分享创建/撤销在消息详情与文件夹 Library 中。
> `notify_admin_on_ingest` 默认 false；开启后新归档消息会 bot 私聊通知 `admin_tg_id`。

### 4.3 本地回复与本地会话

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/messages/{id}/local-replies` | 列出/创建 JSON 本地回复（multipart 上传为 `/local-replies/upload`） |
| GET | `/api/local-replies?message_ids=1,2` | 批量读取消息的本地回复（含作者显示名/头像） |
| DELETE | `/api/local-replies/{id}` | 本地回复移入回收站（软删除） |
| POST | `/api/local-replies/{id}/restore` | 从回收站恢复本地回复 |
| DELETE | `/api/local-replies/{id}/purge` | 永久删除本地回复并清理附件 |
| GET | `/api/local-attachments/{id}` | 读取本地回复附件（`?thumb=1` 缩略图） |
| GET/POST | `/api/local-threads` | 列出/创建本地会话 |
| PATCH/DELETE | `/api/local-threads/{id}` | 重命名/本地会话移入回收站（软删除） |
| POST | `/api/local-threads/{id}/restore` | 从回收站恢复本地会话 |
| DELETE | `/api/local-threads/{id}/purge` | 永久删除本地会话并清理消息/附件/链接 |
| GET | `/api/local-threads/{id}/messages?q=` | 本地会话消息列表/搜索 |
| POST | `/api/local-threads/{id}/messages/upload` | multipart 创建消息（文本 + 文件 + 可选 `reply_to_id`） |
| PATCH/DELETE | `/api/local-messages/{id}` | 编辑/本地消息移入回收站（软删除） |
| POST | `/api/local-messages/{id}/restore` | 从回收站恢复本地消息 |
| DELETE | `/api/local-messages/{id}/purge` | 永久删除本地消息并清理附件/分享链接 |
| POST | `/api/local-messages/{id}/attachments` | 为已有本地消息追加附件 |
| GET | `/api/local-thread-attachments/{id}` | 读取本地会话附件（`?thumb=1`） |
| GET | `/api/local-search?q=` | 全局搜索本地会话消息 |
| GET | `/api/trash/local?limit=&offset=&kind=&q=` | 本地回收站列表（本地会话/消息/回复，支持类型筛选与搜索） |
| POST | `/api/share` | `scope_type` 支持 `message`、`folder`、`local_message`；公开页媒体统一走 `/api/public/share/{token}/media/{media_id}` |
| POST / GET | `/api/collections` | 创建/列出本地会话收集链接（`GET` 支持 `thread_id` 过滤）；同一会话同时仅允许一个未过期链接；创建字段：`thread_id`、可选 `title/hint/expires_in/password/max_submissions/max_total_mb/allow_nickname` |
| PATCH / DELETE | `/api/collections/{token}` | 暂停/恢复（`{"enabled":bool}`）或撤销收集链接；撤销不删除已收集内容 |
| POST | `/api/collections/bulk-delete` | 批量删除收集链接（`{"tokens":[...]}`，最多 200） |
| GET | `/api/public/collect/{token}` | **公开收集元数据**：标题/说明/限制与 `remaining_submissions`/`remaining_bytes`；密码错误 401，无效/暂停/过期 404，达到上限 410 |
| POST | `/api/public/collect/{token}` | **公开匿名提交** multipart（`text`、`nickname`、`files`；需密码时带 `X-Collect-Password`）；只写不读，成功仅返回 `{"ok":true,"created_at":...}`，不返回已有内容、消息 ID 或媒体地址 |

## 5. 媒体

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/media/{id}` | 原始媒体（鉴权；保留原始文件名/扩展名的 Content-Disposition） |
| GET | `/media/{id}?thumb=1` | 缩略图（存在时返回，否则回退原件） |
| GET | `/api/media/{id}/status` | 媒体状态、错误、`stage`（queued/retry_waiting/download/transcode/ready/failed/stopped）、`queue_position`、`job_status`、`attempts/max_attempts`、`next_retry_at`、`retryable` |
| POST | `/api/media/{id}/retry?force=` | 重新入队；`force=true` 立即重试排队/等待退避的任务（running 仍返回 409） |
| POST | `/api/media/{id}/stop` | 停止排队或后续自动重试，任务进入 `cancelled` |
| DELETE | `/api/media/{id}` | 移除未就绪媒体占位（保留消息文本与其他媒体） |
| GET | `/api/custom-emoji/{id}` | 自定义表情渲染图（鉴权；WebP/原件，长缓存） |
| GET | `/api/avatars/{kind}/{tg_id}` | 缓存头像（chat/user；WebP 缩略图优先） |

> 贴纸导出支持 `?format=gif`（`/api/messages/{id}/stickers?format=gif` 等导出入口；见路由实现与测试）。

## 6. 任务队列

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/jobs?status=&type=&limit=&offset=&failed_first=` | 任务分页列表 + 状态/类型统计（含 P50/P95）；`duration_ms` 不含排队；pending 含 `queue_position` |
| POST | `/api/jobs/{id}/retry` | 重试单个失败/已停止任务（running 返回 404） |
| POST | `/api/jobs/{id}/stop` | 停止排队任务或停止后续重试 |
| POST | `/api/jobs/retry` | `{ids?, status?}` 批量重试失败任务 |

## 7. 实时

| 方法 | 路径 | 说明 |
|---|---|---|
| WS | `/ws` | 登录后连接；推送 `{"type":"message","item":{...}}` |

## 8. 归档入口（仅 Bot）

> 归档来源仅为用户**转发/直发**给 bot 的消息，由 bot 进程自动入库；**没有** `t.me` 链接或历史抓取 API。
> `api_id/api_hash` 仅用于自建 Local Bot API Server，不代表用户账号。

## 9. 错误格式与状态码

FastAPI 默认返回：

```json
{"detail": "未登录或会话已过期"}
```

| HTTP | 场景 |
|---|---|
| 400 | 参数/校验失败（如用户名过短、密码过短、访问模式非法） |
| 401 | 未登录 / 会话过期 / 用户名或密码错误 |
| 403 | 尚未完成引导 / 安装令牌无效 / CSRF 校验失败 |
| 404 | 资源不存在（消息、媒体、任务、规则、待审批项） |
| 409 | 未完成引导时尝试登录 |
| 410 | 收集链接已达到提交次数或容量上限 |
| 500 | bot-api 重启失败等内部错误 |

## 10. 计划接口（未实现）

以下端点**当前不存在**，仅作为后续设计目标，请勿在调用方依赖：

- `/api/export`、`/api/export/{job_id}/download`（当前仅 CLI 导出）
- `/api/sync/state`

## 11. 脚本示例

```bash
# 登录后获取 cookie（示例）
curl -c cj -b cj -X POST http://127.0.0.1:8080/api/login \
  -d 'username=admin&password=***'

# 读取消息与任务（GET 免 CSRF）
curl -b cj http://127.0.0.1:8080/api/messages
curl -b cj http://127.0.0.1:8080/api/jobs
```

> 写操作示例需先从 `vaultpup_csrf` Cookie 读取 token，并加请求头
> `X-CSRF-Token: <token>`。
