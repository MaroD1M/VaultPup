# VaultPup

[简体中文](README.md) | **English**

![VaultPup animated banner](docs/screenshots/hero-loop.gif)

> 🐾 **Self-hosted Telegram archive · 自托管 Telegram 归档工具**
> Forward messages to your bot and keep them on your own disk.

VaultPup is a single-user, self-hosted Telegram archive. Save text, photos, videos, voice messages,
documents, stickers and animated emoji to local disk, then browse, search and organize them in a modern
chat-style workspace. **One container · SQLite + local files · no external database or Redis.**

## ✨ Features

- 🐳 **One image / Bot-only**: Bot API with optional Local Bot API; backend, frontend and migrations in one container.
- 💬 **Chat workspace**: chat list, message stream, info drawer, media lightbox/audio player, mobile navigation and PWA.
- 🔎 **Archive & search**: FTS5 full-text search, tags/folders/favorites/notes/reminders, trash & undo, JSON/HTML/ZIP export.
- 🗂️ **Local replies & chats**: inline comment-style replies, `/local` chats, attachments, inline editing, read-only sharing and **public collection links** (`/c/{token}` write-only intake with optional password/expiry/quota and clipboard paste for images and files).
- 🔐 **Access & recovery**: single admin, allowlist/approval/security watch, audit log, encrypted backup and restore.
- 🎨 **Synced appearance**: dark/light themes, self-hosted fonts, wallpaper library and cross-device sync.

## 📸 Preview

> Screenshots use synthetic demo data only — no real accounts, chats, credentials or paths.

<p align="center">
  <img src="docs/screenshots/chat.png" alt="Message stream" width="49%">
  <img src="docs/screenshots/overview.png" alt="Overview" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/local.png" alt="Local chat" width="49%">
  <img src="docs/screenshots/search.png" alt="Search" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/collect.png" alt="Public collection page" width="49%">
  <img src="docs/screenshots/library-shares.png" alt="Share and collection link management" width="49%">
</p>

<details>
<summary>More screenshots: inspector / settings / security / mobile / light mode</summary>

<p align="center">
  <img src="docs/screenshots/inspector.png" alt="Message inspector" width="49%">
  <img src="docs/screenshots/settings.png" alt="Settings" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/security.png" alt="Security watch" width="49%">
  <img src="docs/screenshots/account.png" alt="Account profile" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/chat-detail.png" alt="Source chat" width="49%">
  <img src="docs/screenshots/context-menu.png" alt="Message menu" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/chat-light.png" alt="Light message stream" width="49%">
  <img src="docs/screenshots/settings-light.png" alt="Light settings" width="49%">
</p>
<p align="center">
  <img src="docs/screenshots/mobile-overview.png" alt="Mobile overview" width="22%">
  <img src="docs/screenshots/mobile-chat.png" alt="Mobile chat" width="22%">
  <img src="docs/screenshots/mobile-nav.png" alt="Navigation drawer" width="22%">
</p>

</details>

## 🚀 Quick Start

### Minimal Compose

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
```

Save as `docker-compose.yml` and run:

```bash
docker compose up -d
```

### Compose from this repository (Synology recommended)

```bash
docker compose -f docker-compose.nas.yml up -d
```

First start:

1. Read the setup token: `cat ./data/SETUP_TOKEN` (adjust for your NAS data path)
2. Open `http://<host>:8080/setup` and complete the wizard
3. Forward messages to your bot in Telegram

Pin a version and data directory:

```bash
VAULTPUP_IMAGE=ghcr.io/marod1m/vaultpup:0.1.2 \
VAULTPUP_DATA_DIR_HOST=./data \
docker compose -f docker-compose.nas.yml up -d
```

> Synology, reverse proxy, backup/restore and upgrades: [`manual/quickstart.md`](manual/quickstart.md) / [`manual/operations.md`](manual/operations.md).

## 📚 Docs

[User guide](manual/user-guide.md) · [Quick start](manual/quickstart.md) · [Operations](manual/operations.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

## 📄 License

[MIT](LICENSE) © VaultPup contributors · See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled components and fonts · Only archive content you have the right to save.
