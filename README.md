# VaultPup

![VaultPup 横幅](docs/screenshots/hero.png)

> 🐾 **Self-hosted Telegram archive** — 把消息转发给你的 bot，把记录留在自己的磁盘。

VaultPup 是单用户、自托管的 Telegram 归档工具：文字、图片、视频、语音、文档、贴纸与动态表情保存到本地，
在浏览器里以现代聊天工作台浏览、搜索和整理。**单容器 · SQLite + 本地文件 · 无需外部数据库或 Redis。**

## ✨ 特性

- 🐳 **单镜像 / 纯 Bot**：Bot API + 可选 Local Bot API；一个容器包含后端、前端与迁移。
- 💬 **聊天工作台**：会话列表、消息流、信息抽屉、媒体灯箱/音频播放器、移动端导航与 PWA。
- 🔎 **归档与检索**：FTS5 全文搜索、标签/文件夹/收藏/备注/提醒、回收站与撤销、JSON/HTML/ZIP 导出。
- 🗂️ **本地回复与会话**：消息流内评论式回复、`/local` 本地会话、附件、内联编辑与只读分享。
- 🔐 **访问与恢复**：单管理员、白名单/审批/安全观察、审计日志、加密备份与恢复。
- 🎨 **外观同步**：深浅主题、自托管字体、自定义壁纸图库与跨设备同步。

## 📸 预览

> 截图使用合成演示数据，不含真实账号、聊天、凭据或路径。

| 消息流 | 概览 |
|---|---|
| ![消息流](docs/screenshots/chat.png) | ![概览](docs/screenshots/overview.png) |

| 本地会话 | 搜索 |
|---|---|
| ![本地会话](docs/screenshots/local.png) | ![搜索](docs/screenshots/search.png) |

<details>
<summary>🎬 动态横幅与更多截图（移动端 / 浅色模式 / 设置）</summary>

![VaultPup 动态横幅](docs/screenshots/hero.gif)

| 移动端概览 | 移动端对话 | 导航抽屉 |
|---|---|---|
| <img src="docs/screenshots/mobile-overview.png" width="220" alt="移动端概览"> | <img src="docs/screenshots/mobile-chat.png" width="220" alt="移动端聊天"> | <img src="docs/screenshots/mobile-nav.png" width="220" alt="移动端导航"> |

| 浅色消息流 | 设置 |
|---|---|
| ![浅色消息流](docs/screenshots/chat-light.png) | ![设置](docs/screenshots/settings.png) |

| 消息详情 | 访问控制 |
|---|---|
| ![消息详情](docs/screenshots/inspector.png) | ![安全观察](docs/screenshots/security.png) |

</details>

## 🚀 一键部署

```bash
docker compose -f docker-compose.nas.yml up -d
```

首次启动：

1. 读取安装令牌：`cat ./data/SETUP_TOKEN`（NAS 按实际数据目录调整）
2. 打开 `http://<host>:8080/setup` 完成向导
3. 在 Telegram 中把消息转发给你的 bot

指定版本与数据目录：

```bash
VAULTPUP_IMAGE=ghcr.io/marod1m/vaultpup:0.1.0 \
VAULTPUP_DATA_DIR_HOST=./data \
docker compose -f docker-compose.nas.yml up -d
```

> 群晖、反向代理、备份恢复与旧版迁移见 [`docs/PUBLISHING.md`](docs/PUBLISHING.md)。

## 📚 文档

[完整文档](docs/README.md) · [使用指南](manual/user-guide.md) · [运维手册](manual/operations.md) · [更新记录](CHANGELOG.md) · [安全政策](SECURITY.md)

## 📄 许可证

[MIT](LICENSE) © VaultPup contributors · 请只归档你有权保存的内容。
