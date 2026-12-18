# 配置说明

> **设计原则：尽量不写环境变量。** 除少数非机密运行参数外，所有配置（含 bot token、api 凭据、
> 访问白名单）都在**应用设置界面**完成，并**持久化**在 `/data` 的数据库中。

## 1. 配置来源与优先级

```
首次:   环境变量(完整凭据) ──一次性导入──► 数据库
运行:   数据库为准（设置界面读写，热生效）
调试:   VAULTPUP_FORCE_ENV=1 时环境变量强制覆盖（默认关闭，计划）
```

- 不再要求 `.env` 提供 `BOT_TOKEN/API_ID/API_HASH/WEB_PASSWORD`。
- 机密（bot token、api_hash、管理员密码哈希）用 **Fernet** 加密，密钥 `/data/encryption.key`。
- 首次启动为 `setup` 模式，仅开放 `/setup`（一次性令牌保护）。

## 2. 可选的运行期环境变量（`.env`，非机密）

| 变量 | 默认 | 说明 |
|---|---|---|
| `VAULTPUP_DATA_DIR` | `/data` | 数据根目录（数据库、媒体、密钥、备份） |
| `VAULTPUP_TZ` | `UTC` | 可选兜底展示时区；仅当数据库未设置有效时区时使用 |
| `VAULTPUP_LOG_LEVEL` | `INFO` | 日志级别 |

> 时区以设置界面写入数据库的 `settings.timezone` 为准；`VAULTPUP_TZ`（以及容器 `TZ`）只是可选兜底，数据库设置优先。
> 这些都可留空使用默认值。机密一律走设置界面。

### 2.1 可选 `config.yaml`（非机密）

优先级：**`VAULTPUP_*` 环境变量 > `config.yaml` > 默认值**。支持的嵌套键：

- `app.timezone`（可选兜底；数据库 `settings.timezone` 优先）、`app.data_dir`、`app.secret_key`
- `database.sqlite_path`（数据库固定为 SQLite，无类型/URL 切换）
- `bot.token`、`bot.api_base`、`bot_api.api_id`、`bot_api.api_hash`
- `media.max_file_size_mb`、`media.thumb_max_px`、`media.sticker_format`
- `logging.level`

未列出的键会被忽略；示例见 `config/config.example.yaml`（不含 `${ENV}` 插值，机密请用设置界面或 `VAULTPUP_*`）。

## 3. 自动化导入（已实现）

CI/脚本部署时，可在首次启动时用环境变量一次性导入（导入后以数据库为准）。
**必须同时提供**以下 4 项，否则自动回退 `/setup` 向导：

```ini
VAULTPUP_BOT_TOKEN=...
VAULTPUP_API_ID=...
VAULTPUP_API_HASH=...
VAULTPUP_WEB_PASSWORD=...
# 可选：VAULTPUP_WEB_USERNAME=admin、VAULTPUP_ACCESS_MODE、VAULTPUP_LANGUAGE、VAULTPUP_ADMIN_TG_ID
```

- 已引导后不会再次导入/覆盖。
- 导入后删除 `SETUP_TOKEN`；仍建议首次登录后修改密码。
- `VAULTPUP_FORCE_ENV=1` 强制覆盖仍为计划项。

## 4. 应用设置界面（与当前 UI 对齐）

当前设置界面 `/settings` 包含：

| Tab | 内容 |
|---|---|
| 账户 | 登录名、显示名、密码、头像（跨设备同步，未设置回退品牌 logo） |
| 常规 | 语言（中文/English）、时区（预设选择）、分页、公开基础 URL；外观（即时生效）：主题（system/dark/light）、强调色、壁纸（预设/自定义图片：模糊、图片不透明度、蒙层、填充方式）、消息密度，服务端跨设备同步 |
| Telegram | Bot Token、api_id/api_hash（Local Bot API）、代理 URL、连接测试 |
| 媒体 | 单文件上限（0=不额外限制，仍受 2000MB 限制）、缩略图尺寸、贴纸格式、下载/转码并发、ffmpeg 线程、磁盘配额、临时文件 TTL、全局遮罩 |
| 存储 | 用量、来源占用、重复/孤儿报告与清理、回收站保留与清理、设置导出/导入 |
| 备份 | 立即/定时备份、保留数、加密密码、恢复/校验 |
| 关于 | 版本、许可证、Python/SQLite、DB 路径、站内日志 |

访问控制与任务**不是**设置页内的 Tab，而是独立页面：

| 页面 | 内容 |
|---|---|
| `/access` | 访问模式、白名单搜索/筛选/批量、待审批、审计、多个管理员 ID（逗号分隔）、入库限流 |
| `/jobs` | 队列状态、失败重试 |

> 设置导出/导入仅包含非机密 settings；代理与 bot 凭据不回显、不导出。

> 本产品**仅 Bot 身份（单 Bot）**：没有个人号/MTProto 登录；`api_id/api_hash` 只用于自建 Local Bot API。
> 同一时间仅运行一个 Bot；可在设置中更换 Bot Token / API 凭据（热重启 bot-api，历史归档保留，新消息由新 Bot 接收）。
> 管理员需在「访问控制」页填写 `admin_tg_id`（多个用逗号分隔；绑定后给 bot 发 `/start` 可确认）；
> 否则管理员入库放行与 bot 命令/内联审批不可用。

### 4.1 应用内代理

设置页 Telegram 区块可填写代理 URL（`socks4://`、`socks5://`、`socks5h://`、`http://`、`https://`，可带账号密码），
保存后热重启 bot-api。实现方式为 `proxychains4` 包裹 bot-api，仅 **Telegram 出站** 走代理；
应用↔`127.0.0.1` 本地通信直连。运行镜像需有 `proxychains4`，否则保存会被拒绝。
该方案依赖 LD_PRELOAD，属实验性；真实连接/性能需实机确认，更稳的是网络层 VPN 或就近部署。

## 5. 数据库

### 仅 SQLite（零配置）

数据库固定为 SQLite，数据在 `/data/db/vaultpup.db`，WAL 模式；无需额外配置，不提供切库开关或外部数据库连接串。
Docker 部署下无需额外数据库服务。

> **仅 SQLite**：不再支持也不测试其它数据库。

## 6. 访问控制（白名单）

在独立页面 **`/access`（访问控制）** 配置，无需改环境变量：

- **访问模式**：`personal`（仅管理员）/ `allowlist`（白名单）/ `open`（全部允许，谨慎）。
- **待审批**：未知用户/频道/群组首次触发时进入列表，可「允许 / 拒绝」。
- **规则**：按 `user/chat/channel/group` + `ingest/sync` 维度管理，可搜索/筛选/批量删除；管理员 ID 支持逗号分隔多个。
- **管理命令**（bot，管理员可用）：`/allow @user`、`/allow <chat_id>`、`/deny ...`、
  `/pending`、`/rules`、`/mode personal|allowlist|open`。
- **审计日志**：记录所有放行/拒绝/设置变更。

详见 `docs/11-settings-and-access.md`。

## 7. 配置校验与查看

```bash
docker compose exec vaultpup vaultpup config check    # 离线校验
docker compose exec vaultpup vaultpup config show     # 脱敏后的生效配置
```

## 8. 持久化

- 唯一必需挂载：`./data:/data`。
- 升级/重建容器后，设置、白名单、会话、媒体保持不变。
- 备份必须包含 `encryption.key`；缺失将无法解密机密与会话。
