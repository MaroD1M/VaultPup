# Third-Party Notices

VaultPup 自身代码和原创文档、图标、预览素材采用根目录 [`LICENSE`](LICENSE) 中的 MIT 许可证。

本项目不复制下列上游项目的 GPL 代码；对它们的许可说明仅用于合规记录。

## 随镜像或前端分发的组件

| 组件 | 版本 / 来源 | 许可证 | 许可文本 |
|---|---|---|---|
| Inter Variable | `@fontsource-variable/inter` 5.x；The Inter Project Authors | SIL Open Font License 1.1 | [`licenses/Inter-OFL-1.1.txt`](licenses/Inter-OFL-1.1.txt) |
| Noto Sans SC Variable | `@fontsource-variable/noto-sans-sc` 5.x；Google Inc. | SIL Open Font License 1.1 | [`licenses/NotoSansSC-OFL-1.1.txt`](licenses/NotoSansSC-OFL-1.1.txt) |
| Telegram Bot API | `tdlib/telegram-bot-api`，Dockerfile 固定提交 `5df614c91dab8662cfbb24a501ec89949fdcfebb` | Boost Software License 1.0 | [`licenses/telegram-bot-api-LICENSE.txt`](licenses/telegram-bot-api-LICENSE.txt) |
| FFmpeg | Debian Bookworm `ffmpeg` 软件包 | 以镜像内 `/usr/share/doc/ffmpeg/copyright` 为准（含 LGPL/GPL 组件） | Debian 软件包随附 |
| Python / npm 依赖 | 见 `requirements.lock`、`frontend/package-lock.json` | 各自上游许可证（MIT / BSD / Apache-2.0 等） | 安装包内及上游仓库随附 |

## 仅借鉴设计、未复制代码的参考项目

- `GeiserX/Telegram-Archive`（GPLv3）
- `Ajaxy/telegram-tt`（GPLv3）
- `morethanwords/tweb`（GPLv3）

## 重新生成与核对

- 本文档随运行镜像复制到 `/app/THIRD_PARTY_NOTICES.md`，许可文本位于 `/app/licenses/`。
- 更新锁定依赖或镜像内组件后，应同步核对版本、许可证与许可文本。
- 本文档是项目内合规记录，不构成法律意见。
