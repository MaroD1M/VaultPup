# Changelog

## 0.1.0 (2026-12-16)

首个 VaultPup 正式版本。

### Highlights

- **单容器自托管 Telegram 归档**：纯 Bot 身份，支持官方 Bot API 与自建 Local Bot API；SQLite WAL + 本地媒体目录，无需外部数据库或 Redis。
- **现代聊天工作台**：图标栏、会话列表、消息流与信息抽屉；移动端底部导航；深浅主题、壁纸图库与跨设备外观同步；PWA。
- **归档与检索**：FTS5 全文搜索、搜索语法与保存搜索、标签/文件夹/收藏/备注/提醒、回收站与撤销、JSON/HTML/ZIP 导出与导入。
- **本地会话与回复**：消息流内评论式回复、`/local` 本地会话、附件、内联编辑与只读公开分享。
- **访问与安全**：单管理员、白名单/拒绝规则、待审批、安全观察、审计日志、限流、加密备份与恢复。
- **可靠性与体验**：存储备份页重构与来源占用折叠；Edge 最小化不再自动弹回；移除虚拟列表废弃属性；统一键盘/ARIA/焦点与滚动锁。
- **品牌**：正式启用 **VaultPup** 名称与 Doge Logo；精简 README；新增静态与循环动态宣传横幅；favicon 统一透明 Logo。

### Tests

- 后端 452 项测试、`ruff`、`mypy`、前端构建、视觉回归（28 场景 + 8 项键盘/无障碍）、E2E smoke 与本地预检通过。
- 真实 Telegram / Local Bot API、群晖实机与 Docker 多架构需按 `docs/verification-runbook.md` 验收。
