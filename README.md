# VaultPup

**简体中文** | [English](README.en.md)

![VaultPup 动态横幅](docs/screenshots/hero-loop.gif)

> 🐾 **自托管 Telegram 归档工具 · Self-hosted Telegram archive**
> 把消息转发给你的 bot，把记录留在自己的磁盘。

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

<p align="center">
  <img src="docs/screenshots/chat.png" alt="消息流" width="49%">
  <img src="docs/screenshots/overview.png" alt="概览" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/local.png" alt="本地会话" width="49%">
  <img src="docs/screenshots/search.png" alt="搜索" width="49%">
</p>

<details>
<summary>更多截图：桌面详情 / 设置 / 安全 / 移动端 / 浅色模式</summary>

<p align="center">
  <img src="docs/screenshots/inspector.png" alt="消息详情" width="49%">
  <img src="docs/screenshots/settings.png" alt="设置" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/security.png" alt="安全观察" width="49%">
  <img src="docs/screenshots/account.png" alt="账户资料" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/chat-detail.png" alt="来源对话" width="49%">
  <img src="docs/screenshots/context-menu.png" alt="消息菜单" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/chat-light.png" alt="浅色消息流" width="49%">
  <img src="docs/screenshots/settings-light.png" alt="浅色设置" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/mobile-overview.png" alt="移动端概览" width="22%">
  <img src="docs/screenshots/mobile-chat.png" alt="移动端对话" width="22%">
  <img src="docs/screenshots/mobile-nav.png" alt="导航抽屉" width="22%">
</p>

</details>

## 🚀 一键部署

### 最小 Compose

```yaml
services:
  vaultpup:
    image: ghcr.io/marod1m/vaultpup:latest
    container_name: vaultpup
    restart: unless-stopped
    network_mode: bridge
    stop_grace_period: 30s
    ports:
      - "8080:8080"
    volumes:
      - ./data:/data
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://127.0.0.1:8080/healthz"]
      interval: 30s
      timeout: 5s
      retries: 5
      start_period: 40s
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

保存为 `docker-compose.yml` 后执行：

```bash
docker compose up -d
```

### 使用仓库 Compose（群晖推荐）

```bash
docker compose -f docker-compose.nas.yml up -d
```

首次启动：

1. 读取安装令牌：`cat ./data/SETUP_TOKEN`（NAS 按实际数据目录调整）
2. 打开 `http://<host>:8080/setup` 完成向导
3. 在 Telegram 中把消息转发给你的 bot

指定版本与数据目录：

```bash
VAULTPUP_IMAGE=ghcr.io/marod1m/vaultpup:0.1.1 \
VAULTPUP_DATA_DIR_HOST=./data \
docker compose -f docker-compose.nas.yml up -d
```

> 群晖、反向代理、备份恢复与升级见 [`manual/quickstart.md`](manual/quickstart.md) / [`manual/operations.md`](manual/operations.md)。

## 📚 文档

[使用指南](manual/user-guide.md) · [部署快速开始](manual/quickstart.md) · [运维手册](manual/operations.md) · [更新记录](CHANGELOG.md) · [安全政策](SECURITY.md)

## 📄 许可证

[MIT](LICENSE) © VaultPup contributors · 第三方组件与字体许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) · 请只归档你有权保存的内容。
