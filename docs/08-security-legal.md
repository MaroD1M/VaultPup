# 08 · 安全与合规

## 1. 威胁模型（摘要）

| 资产 | 威胁 | 缓解 |
|---|---|---|
| Bot Token | 泄露=他人可操纵 bot | 仅数据库加密/容器内、不写日志、可轮换 |
| 归档数据 | 越权访问 / 泄露 | 登录鉴权、媒体路由鉴权、分享令牌 scope 限权 |
| 数据库 | 损坏/丢失 | WAL、定时备份、校验 |
| 主机磁盘 | 物理/云盘泄露 | 建议全盘加密；敏感场景可加密卷 |

## 2. Telegram 合规红线（务必遵守）

来自 [Telegram API Terms of Service](https://core.telegram.org/api/terms)：

- **1.4 禁止**：未经用户知情同意的代为操作；**阻止自毁内容消失**；篡改已读/在线状态（ghost mode）；
  阻止正在输入状态等。
  → **因此本项目不实现「保存阅后即焚/自毁消息」「ghost 模式」。**
- **1.5 禁止**：将 Telegram 数据用于训练/微调 AI/ML 模型。
  → 本项目不提供 AI 摘要/OCR/转写功能，也不将归档数据外发用于训练。
- **1.1**：须以「最大谨慎」保护用户隐私；遵守 Security Guidelines。
- **2.1**：须使用自己的 `api_id`；第三方客户端须符合命名/品牌规范。
- **服务条款**：禁止 spam、scam、群发、批量加群、抓取成员等滥用行为。

### 2.1 身份边界：仅 Bot（安全决策）

个人账号（MTProto/Telethon）虽能抓链接与历史，但存在 **FloodWait、限制、封号** 等不可控风险，
且保存自毁内容、训练 AI 等行为明确违反 Telegram ToS。因此本项目**明确不接入个人账号**：

- 不使用、不保存任何用户会话；不提供手机号登录。
- 不抓取任意 `t.me` 链接；不同步聊天历史。
- 归档来源仅为用户**主动转发给 bot** 的消息。
- 消息类型与更新取舍（忽略/非目标）见 `docs/12-bot-capability-matrix.md`。

### 2.2 Bot 身份

- 自建 Local Bot API 仍以 **bot 独立身份**运行，封号风险≈0；`api_id/api_hash` 仅用于该 server。
- 局限：bot 无法访问未加入的聊天、读不到历史——这是为规避账号风险而**有意接受**的取舍。

## 3. 应用安全设计

### 3.1 鉴权

- 默认单用户；用户名/密码登录，密码使用 **scrypt** 哈希（当前实现）。
- 会话 Cookie：`HttpOnly`、`SameSite=Lax`（`Secure` 在反代 HTTPS 时由部署层保证）。
- **CSRF（已实现）**：服务端下发 Cookie `vaultpup_csrf`，写操作（`POST/PUT/PATCH/DELETE`）需带请求头
  `X-CSRF-Token`；`GET/HEAD` 免校验；`/api/login`、`/api/setup/*` 与公开收集提交 `/api/public/collect/*` 豁免。详见 `manual/api.md`。
- 失败登录限速：5 次/分钟/IP + 用户名，命中返回 429；成功登录清空计数。

### 3.2 授权

- 资源级校验：媒体/任务/规则等接口均需登录。
- 分享：高熵 token、可过期/撤销；公开只读接口校验 scope，媒体访问同样校验 token 与归属；`/s/{token}` 页只读。
- 收集：独立 `collection_links` 表与 `/api/public/collect/{token}` 只写接口；不返回已有内容/附件地址，成功响应不暴露内部消息 ID；同线程仅一个未过期链接；支持可选密码、有效期、提交次数/总容量配额与暂停/撤销；按 IP+token 限流，审计失败不影响已提交内容；删除收集消息回退配额。

### 3.3 输入与输出

- 文本实体按白名单渲染，杜绝 XSS；模板默认转义。
- 文件名清洗，路径使用内容寻址（不信任用户文件名）。
- 媒体响应带正确的 `Content-Type`，未知/危险类型用 `application/octet-stream` + `attachment`。
- 管理员命令中的 `t.me` 链接仅做白名单解析以识别用户名，**不发起任何网络请求**（无 SSRF 面）。

### 3.4 密钥与配置

- `.env` 不入库、不打日志；`config` 中的密钥字段用环境变量覆盖。
- 机密（bot_token/api_hash/管理员密码哈希等）使用 `cryptography.Fernet` 加密入库
  （密钥文件 `data/encryption.key`，需与数据库一并备份）。
- 日志脱敏：Bot Token、密码、代理 URL 永不入日志。
- **说明**：首启 `setup_token` 仅写入 `/data/SETUP_TOKEN`（不输出到日志），引导完成后删除；
  请限制日志访问，不要公开上传容器日志。
- 代理 URL 加密存 `secrets`；为 proxychains 生成的 `/data/bot-api/proxychains.conf` 含明文代理凭据，
  文件权限 0600、仅本地卷；清除代理时删除。该方案依赖 LD_PRELOAD，属实验性，需实机验证。

### 3.5 依赖与供应链

- 固定基础镜像版本；Python 依赖使用 `requirements.lock`；CI 运行 `pip-audit`。
- 不引入来源不明的二进制。
- Dockerfile / `docker-compose.yml` / Docker workflow 默认固定 `BOT_API_REF=5df614c91dab8662cfbb24a501ec89949fdcfebb`；可用仓库变量覆盖。仍需在实机验证构建与上游兼容性。
- **验证范围**：Docker 镜像构建、真实 Telegram/Local Bot API 均**未在本环境验证**。

## 4. 数据保护

- 所有归档数据默认只存本地 `/data`；无云同步。
- 建议宿主机启用磁盘加密（LUKS 等）。
- 备份文件加密后存放；`encryption.key`、数据库、媒体都需纳入备份策略。
- 本地消息软删除：`DELETE /api/messages/{id}` 移入回收站；永久删除时才清理无引用媒体/缩略图与消息分享链接，**不影响 Telegram 原消息**。
- 本地会话/本地消息/本地回复软删除：删除仅标记进入回收站，附件保留到永久删除或保留期清理；回收站期间分享与收集链接不可访问，恢复后可用。
- 公开收集附件仍保存在 `/data/local`；不提供匿名读取，仅管理员登录后可在本地会话查看/下载。

## 5. 运维安全清单

- [ ] 反向代理启用 HTTPS（Caddy/Nginx），仅暴露 8080。
- [ ] 修改默认密码。
- [ ] 宿主防火墙限制访问来源。
- [ ] 定期轮换 Bot Token（如泄露）。
- [ ] 备份并加密 `data/`；定期做恢复演练。
- [ ] 监控磁盘、任务失败次数。

## 6. 免责声明模板（README/UI 均建议展示）

> VaultPup 仅用于归档你**有权保存**的内容。请遵守 Telegram 服务条款与当地法律。
> 本项目仅使用 Bot 身份，不接入个人账号；保存自毁消息、训练 AI 等行为被 Telegram 明令禁止。
> 因使用不当造成的账号、数据或法律后果由使用者自行承担。
