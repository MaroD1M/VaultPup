# 10 · 参考项目与借鉴点

> 原则：**只借鉴设计思想与交互，不复制 GPLv3 代码到自有代码库。** 下表标注许可证与可复用的点。

## 1. 接入 / 抓取

| 项目 | 许可 | 借鉴点 | 是否复用代码 |
|---|---|---|---|
| `tdlib/telegram-bot-api` | Boost 等 | `--local` 大文件能力、镜像内进程 | 以可执行文件随镜像分发 |
| `iskoldt-X/savebot` | MIT | Bot 保存文本/图片/视频、MTProto 突破 20MB | 可参考（MIT） |
| `phpgao/teledrop` | MIT | 按 chat/date 归档、转发隔离、caption sidecar、SQLite 记录、重试 | 可参考（MIT） |
| `botnick/telegram-media-downloader` | 见仓库 | `t.me` 链接、历史回填、去重、Web 面板 | 借鉴设计 |
| `x-hachiroku/tgsync` | 见仓库 | 消息/媒体同步、硬链接去重 | 借鉴设计 |
| `showthesunli/telegram-logger` | 见仓库 | 编辑/删除追踪、加密存储 | 借鉴设计 |

## 2. 归档 / 数据模型 / 聊天式 UI

| 项目 | 许可 | 借鉴点 | 是否复用代码 |
|---|---|---|---|
| `GeiserX/Telegram-Archive` | **GPLv3** | 最接近的「本地聊天式查看器 + 全媒体(含贴纸) + 来源/编辑/删除 + SQLite（上游亦支持外部数据库）」 | **否，仅借鉴** |
| `VenenoSix24/telegram-archive-bot` | 见仓库 | 消息映射、来源/Tag/评级、FTS5、FastAPI+Vue 后台 | 借鉴设计 |
| `AhFeil/extract_forward_tgbot` | MIT | 转发来源解析、文本/内链提取、推送到网页 | 可参考（MIT） |
| `usememos/telegram-integration` | 见仓库 | bot→Memos 备忘流映射 | 借鉴设计 |
| `Magerko/TelegramHelper` | 见仓库 | 本地镜像 + FTS5 + faster-whisper 转写 | 借鉴设计 |

## 3. UI 组件（原生外观）

| 项目 | 许可 | 用途 | 约束 |
|---|---|---|---|
| `Ajaxy/telegram-tt` (Web A) | **GPLv3** | 消息气泡/媒体/贴纸渲染实现思路 | 不复制；复制则整体 GPLv3 |
| `morethanwords/tweb` (Web K) | **GPLv3** | 同上 | 同上 |

> 本项目 UI 采用自研的 **Vue 3 + Tailwind + Reka UI 原语**（不复制 GPLv3 上游代码），
> 避免许可传染，同时保留「像 Telegram」的视觉与交互。

## 4. 媒体 / 贴纸

| 项目/库 | 许可 | 用途 |
|---|---|---|
| `rlottie-python` | MIT/BSD | TGS(Lottie) → WebP/GIF |
| `python-lottie` | MIT | TGS 解析与转换备选 |
| `Utolaris/LottieForge` | 见仓库 | TGS→WebM/WebP/GIF 参考 |
| `saeedtahmtan/teleemoji` | 见仓库 | TGS→WebP 批处理参考 |
| FFmpeg | LGPL/GPL（视编译） | 视频转码/抽帧/GIF |

## 5. 能力对照（谁覆盖了你的哪些需求）

| 需求 | savebot | teledrop | archive-bot | Telegram-Archive | VaultPup |
|---|---|---|---|---|---|
| 转发给 bot | ✅ | ✅ | ✅ | ❌(账号) | ✅ |
| 抓 t.me/历史 | ❌ | ❌ | 部分 | ✅ | —（Bot-only，已弃用） |
| 大文件(>50MB) | MTProto | MTProto | ❌ | MTProto | Local Bot API |
| 本地聊天式 UI | ❌ | ❌ | 后台 | ✅ | ✅ |
| 全媒体含贴纸 | 部分 | ✅ | 引用 | ✅ | ✅ |
| 来源/转发人 | 部分 | 部分 | ✅ | ✅ | ✅ |
| 单镜像单容器 | ❌ | ❌ | 部分 | 多容器 | ✅ |

## 6. 结论

没有单一上游项目满足全部需求：

- **能力**最全：`Telegram-Archive`（但仅账号、非 bot、GPLv3、多容器）。
- **转发归档**最贴合：`savebot` / `teledrop` / `archive-bot`。
- **大文件+低风险**：自建 Local Bot API。

VaultPup 的差异化 = **纯 Bot 身份（单 Bot、零账号风险）+ 单镜像 + 自研聊天式 UI + 全媒体/贴纸 + 本地化**。
参考项目中的 MTProto/历史/链接、外部数据库能力仅作上游了解，不纳入本项目范围：本项目仅使用 SQLite（WAL），不做多账号 / 多 Bot 并发；AI/OCR/语音转写同样不纳入。
若未来改变范围，需要重新评估 ToS、隐私与外部服务风险。


## 字体与静态资源

- `Inter Variable`（SIL OFL 1.1）：拉丁/数字/界面正文，通过 `@fontsource-variable/inter` 自托管。
- `Noto Sans SC Variable`（SIL OFL 1.1）：中文/CJK 统一显示，通过 `@fontsource-variable/noto-sans-sc` 按 unicode-range 分包加载。
- 彩色 emoji 使用操作系统原生 emoji 字体栈，不内置大体积彩色字体；不加载任何在线字体 CDN。
