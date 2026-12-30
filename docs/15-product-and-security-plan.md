# 15 · 安全、账户与发布自检

> 本文记录当前安全模型、账户资料/外观同步规则与最近发布自检。历史产品计划见 `CHANGELOG.md` 与 Git 历史。

## 1. 身份与权限模型

- **Web 登录**：当前为单管理员账号（`users` 表一行）；支持修改登录名、显示名、密码、头像。
- **Telegram 身份**：仅 Bot API；不支持个人号/MTProto。管理员通过 `admin_tg_id` 绑定 Telegram 用户 ID。
- **访问模式**：
  - `personal`：仅管理员来源；其他来源不归档。
  - `allowlist`：管理员 + 白名单；未知来源进入待审批。
  - `open`：全部放行（高风险，谨慎使用）；仅表示 Telegram 入库策略，不是 Web 注册开关。
- 判定顺序：管理员 > 显式 deny > 模式（open/personal）> allow > pending；显式 `deny` 始终优先。

## 2. 待审批与安全观察

- 白名单模式下未知用户/群/频道互动进入「待审批」；点击「允许」会写入对应 `allow` ingest 规则，
  点击「拒绝」写入 `deny` 规则，并记录审计。
- 安全观察只保存判断所需的最小元数据（来源、事件类型、媒体数量/大小、正文长度、哈希），
  不保存正文、媒体文件、缩略图、原始 JSON、命令参数。
- 安全观察列表默认只显示「观察中」。拉白/拒绝/忽略后记录进入历史状态，不再出现在观察列表；
  历史筛选（全部/已拉白/已拒绝/已忽略）中只提供删除操作，筛选下拉切换即生效。
- 安全观察是审计/处置记录，不是临时队列；保留期由 `security_retention_days` 控制（0=手动清理）。

## 3. 账户资料与头像

- 修改登录名/密码必须验证当前密码；密码至少 8 位；修改后递增 `session_version`，
  其他设备会话失效，当前设备自动换发新 Cookie。
- 头像限制 5MB，仅接受 JPEG/PNG/WebP；服务端用 PIL 重编码为 512×512 WebP 并生成缩略图，
  移除 EXIF，不接受 SVG/GIF。
- 头像存于 `/data/profile/avatars/`；未设置时显示品牌 logo。
- 资料、密码、头像变更均写审计日志，不记录密码或原始上传内容。

## 4. 外观同步与本地数据

- 自定义壁纸与外观参数（壁纸模式、模糊度、图片不透明度、蒙层强度、填充方式、强调色、密度）
  存入 `settings` 表并通过 `/api/appearance*` 跨设备同步。
- 上传壁纸存于 `/data/profile/wallpapers/`，限制 1.5MB，仅接受 JPEG/PNG/WebP/GIF；
  静态图重编码去除元数据，支持图库选择与删除，清除当前选择时保留已上传图片。备份归档包含整个 `profile/` 目录。
- 旧版本浏览器 `localStorage` 的 data URL 壁纸在首次登录时自动迁移到服务端。
- 不加载外部字体/图片 CDN；字体自托管，自定义外部壁纸 URL 仅由用户主动填写。

## 5. 隐私与运维要点

- 仅归档有权保存的内容；不实现阅后即焚/自毁消息抓取；不做 AI 训练或外部识别调用。
- 数据库、媒体、密钥、账户头像、壁纸、本地会话均在 `/data`；备份恢复包含 `media/`、`local/`、`profile/`、`encryption.key`。
- 敏感字段加密存储；日志脱敏；站内日志与运行诊断不暴露 token/密码。
- 部署建议仅暴露 8080，HTTPS 终结在反向代理；升级保留 `/data` 挂载。

## 6. 发布自检

### 0.1.3（2026-12-30，已发布）

- 版本一致：`pyproject.toml`、`src/vaultpup/__init__.py`、`src/vaultpup/web/app.py`、`frontend/package.json`、`frontend/package-lock.json`、`CHANGELOG.md` 与部署示例均为 `0.1.3`。
- 新增能力：本地会话/本地消息/本地回复软删除与回收站（恢复、永久删除、保留期清理、收集配额重算、附件与分享/收集链接可用性）；搜索页支持「全部 / 消息流 / 本地会话」范围合并检索、作者别名与附件文件名检索、保存搜索范围；整理页缓存与静默刷新；本地删除撤销、深链旧消息加载；回收站类型筛选/关键词搜索/分页；关于页许可证与第三方声明 HTML 页；离线文档静态页。
- 数据迁移：`0023_local_trash` 为本地会话/消息/回复增加 `is_deleted`/`deleted_at`；`0024_local_trash_indexes` 增加回收站与活跃消息查询索引。
- UI/可访问性：搜索状态同步路由 query、移动端筛选与触控细节优化、Toast 撤销操作、整理页分栏 `tablist` 与搜索范围 `radiogroup` 键盘支持。
- 验证：后端 479 项测试、ruff、mypy、前端构建通过；搜索/整理/回收站视觉基线已更新，当前环境其余页面存在浏览器/字体渲染差异（非代码回归）。
- 本地镜像：当前环境无 Docker，基于 0.1.2 linux/amd64 运行时镜像做 OCI 层更新生成 `dist/vaultpup-0.1.3-amd64.tar` / `.tar.gz` 与 `dist/vaultpup-local.tar`，已核对应用版本、迁移、法律页与离线文档；同时修复迁移 0023 在旧容器占用时可能触发表锁的问题（原生 ADD COLUMN + 幂等重试 + busy_timeout 30s）。
- 远端：`main`（`d8db656`）与 tag `v0.1.3` 已推送；CI、E2E Smoke、Docker Image Actions 全部通过；GHCR 已发布 `0.1.3` / `0.1` / `latest`（digest `sha256:fa2ac88187354cd33762d31c3591951ee350574a217f2c84a0dfca341a2f8d58`，linux/amd64）；GitHub Release `v0.1.3` 已创建并设为 latest。
- 边界：真实 Telegram / Local Bot API 与群晖实机导入仍需按 `docs/verification-runbook.md` 验收。

### 0.1.2（2026-12-24，已发布）

- 版本一致：`pyproject.toml`、`src/vaultpup/__init__.py`、`src/vaultpup/web/app.py`、`frontend/package.json`、`frontend/package-lock.json`、`CHANGELOG.md` 与部署示例均为 `0.1.2`。
- 新增能力：本地会话公开收集链接（`/c/{token}` 只写提交、剪贴板粘贴、密码/有效期/提交与容量配额、暂停/恢复/撤销、来源识别与配额回退）、分享管理统一（状态/预览/访问统计/混合批量）、多分辨率布局与公共页共享外壳。
- 数据迁移：`0021_collection_links` 新增 `collection_links`；`0022_local_message_origin` 为 `local_thread_messages` 增加 `origin` / `collection_token`。
- 安全：独立收集表与只写公开路由；仅 `/api/public/collect/*` 写操作豁免 CSRF；密码尝试/令牌/IP 限流；审计失败不影响已提交内容；反代 `FORWARDED_ALLOW_IPS` 文档补充。`pip-audit` 对 Pillow `CVE-2026-137940` 做显式忽略（当前无修复版本；项目不调用 `ImageMath`）。
- 验证：后端 464 项测试、ruff、mypy、前端构建、E2E smoke、视觉回归 30 场景 + 8 项键盘/无障碍、本地预检通过；README 预览图按合成数据重新生成（新增收集页与分享管理），横幅升级为 1600×800 / 256 色 / 无抖动。
- 远端：`main`（`c21ecbd`）与 tag `v0.1.2` 已推送；CI、E2E Smoke、Docker Image Actions 全部通过；GHCR 已发布 `0.1.2` / `0.1` / `latest`（digest `sha256:857c3eef1bca61cb53b1729011d6f84bd1619f12c47b65885c9faafca33e4441`，linux/amd64）；GitHub Release `v0.1.2` 已创建并设为 latest。
- 边界：真实 Telegram / Local Bot API 与群晖实机导入仍需按 `docs/verification-runbook.md` 验收。

### 0.1.1（2026-12-18，已发布）

- 版本一致：`pyproject.toml`、`src/vaultpup/__init__.py`、`src/vaultpup/web/app.py`、`frontend/package.json`、`frontend/package-lock.json`、`CHANGELOG.md` 与部署示例均为 `0.1.1`。
- UI 收口：设置拆分「存储」「备份」页签；消息流/来源会话统一正序时间线；来源列表与“全部消息”计数实时同步；移动端长消息/多图折叠与 PWA 安全区/键盘适配；搜索高级筛选与任务概览重构。
- 许可：`LICENSE` 保持纯 MIT；新增 `THIRD_PARTY_NOTICES.md`、`licenses/`、`frontend/public/legal/` 并纳入镜像与 Python 分发包；README 与设置页「关于」提供入口；GitHub 已识别许可证为 MIT。
- 验证：后端 455 项测试、ruff、mypy、前端构建、视觉回归 28 场景 + 8 项键盘/无障碍、E2E smoke 通过；README 预览截图由 `make docs-screenshots` 用合成数据重新生成。
- 本地预检：无 Docker 环境，以 `ghcr.io/marod1m/vaultpup:0.1.0` 运行时为基础做 OCI 重打包验证本地运行文件；正式镜像由远端 Docker 构建生成（linux/amd64）。
- 远端：`main` 与 tag `v0.1.1` 已推送；GitHub Actions CI 与 Docker 构建通过，GHCR 已发布 `0.1.1` / `0.1` / `latest`。tag 上的 E2E 因虚拟滚动回收节点断言失败，测试已在 `main` 修复并通过。
- 边界：真实 Telegram / Local Bot API、群晖导入与 Docker 多架构仍需 `docs/verification-runbook.md` 实机验收。

### 0.1.0（2026-12-16）

- 品牌一致：全站名称统一为 **VaultPup**；包名/CLI/模块为 `vaultpup`，环境变量 `VAULTPUP_*`，Cookie `vaultpup_session` / `vaultpup_csrf`，镜像 `ghcr.io/marod1m/vaultpup`。
- 资源：Doge Logo、透明 favicon、PWA/maskable 图标、静态 hero 与循环动态 GIF 横幅；README 精简结构与预览。
- 验证：后端 452 项测试、ruff、mypy、前端构建、视觉回归 28 场景 + 8 项键盘/无障碍、E2E smoke 与 `scripts/verify-local.sh` 通过。
- 远端：新仓库 `MaroD1M/VaultPup` 已发布，tag `v0.1.0` 触发的 CI / E2E / Docker 构建均通过。
- 边界：真实 Telegram / Local Bot API、群晖与 Docker 多架构仍需 `docs/verification-runbook.md` 实机验收。
