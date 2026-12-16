# 06 · 媒体与贴纸管线

## 1. 媒体类型与来源

| 类型 | Bot API (`Local`) | 处理 |
|---|---|---|
| photo | `photo[-1].file_id` | 原图 + 缩略图 |
| video | `video.file_id` | 保留原文件 + 封面 |
| animation(GIF) | `animation.file_id` | 保留 mp4/webm |
| document | `document.file_id` | 命名、MIME |
| audio / voice | `audio.file_id` / `voice.file_id` | 保留原件（不提供转写） |
| video_note | `video_note.file_id` | 保留 |
| **sticker static** | `sticker(webp)` | WebP 直接透出 |
| **sticker animated** | `sticker(webm)` | WebM(VP9+alpha) |
| **sticker video(TGS)** | `sticker(tgs)` | rlottie→WebP/GIF |

> Bot 下载走 Local Bot API 的 `getFile` 返回的**本地绝对路径**，复制到临时目录后去重入库，无需 HTTP 下载。
> 上限：Local Bot API 下载/上传均至 **2000MB**（云 Bot API 为下载 20MB / 上传 50MB）。
> 相册、忽略项与非目标见 `docs/12`（例如 paid media / story 不落地）。

## 2. 下载流程

```
enqueue(download, {media_id, source, file_id})
  → worker 取任务
  → 若 media 已 ready（去重命中）→ 直接结束
  → 下载到 /data/media/tmp/<...>
  → 计算 sha256 / 读取 file_unique_id
  → dedup.put()：blobs/<sha256> (已存在则用硬链接)
  → 生成缩略图/贴纸转码
  → 更新 media(status=ready, blob_path, thumb_path)
  → 失败：attempts++，退避 next_run_at，超限标 failed
```

### 状态机

```
pending ──► downloading ──► ready
   ▲              │
   └──── failed ◄─┘ (可手动重试 /retry)
```

## 3. 去重

1. **内容层（已实现）**：下载后 `sha256` 相同 → 复用同一 blob（跨来源去重）。
2. **协议层（已实现）**：下载前按 `telegram_file_unique_id` 命中已就绪媒体并复用 blob/缩略图。
3. 存储布局：

```
/data/media/
├── blobs/<sha256>              # 唯一物理副本
├── thumbs/<media_id>.webp      # 缩略图（可按需重建）
├── stickers/<media_id>.webp|webm|gif
└── tmp/<uuid>.part             # 下载临时文件，定期清理
```

## 4. 缩略图与封面

- 图片：Pillow 生成 `max 512px` 的 WebP 缩略图（实际边长以配置为准）。
- 视频：`ffmpeg -ss 1 -frames:v 1` 抽帧作封面。
- 文档/音频/语音：文件卡片显示类型图标、文件名、扩展名、大小；PDF 等有缩略图的文档显示预览卡，点击打开原文件。
- 动态贴纸：WebM 直接 `<video>` 播放，点击打开视频预览；TGS 使用转码后的 WebP/GIF 预览；静态贴纸走图片灯箱。
- 防剧透：所有媒体/文件卡统一遮罩，媒体元素在未揭示前不可点击，揭示后再允许预览/下载。
- **Telegram thumbnail 优先（已实现）**：视频/动画/文档/语音/贴纸读取 `thumbnail.file_id`，worker 先用它生成
  `thumbs/<id>.webp`；失败/缺失再回退 ffmpeg/Pillow。照片仍下载原图后本地生成。
- HEIC：**计划/未验证**。代码对 `pillow-heif` 有可选注册，但未纳入管线验证与测试。

## 5. 贴纸（重点）

### 5.1 三种格式

| 格式 | 特征 | 展示 |
|---|---|---|
| `static` | WebP（可能动态） | `<img src>` |
| `animated` | WebM（VP9 + alpha） | `<video autoplay loop muted>` |
| `tgs` | gzip 压缩的 Lottie JSON | 先转码为 WebP/GIF，后 `<img>/<video>` |

### 5.2 TGS 转码

使用 `rlottie-python`：

```python
from rlottie_python import LottieAnimation
with LottieAnimation.from_tgs(tgs_path) as anim:
    anim.save_animation(out_webp)   # 动画 WebP（带 alpha）
    # 或 anim.save_animation(out_gif)
```

- 缓存产物：`stickers/<media_id>.webp`；`/media/{id}?format=gif` 可按需生成/复用 GIF。
- 转换在 `MediaWorker` 中进行；主格式失败时尝试 GIF 首帧再转 WebP 缩略图。
- 贴纸包导出：`vaultpup db export --stickers out.zip [--gif]`（仅 ready 贴纸；GIF 转码失败回退原文件）。

### 5.3 Emoji / 自定义表情（已实现）

- 消息实体 `custom_emoji` 按 `custom_emoji_id` 收集并入队 `custom_emoji` 任务。
- worker 调用 `getCustomEmojiStickers`，下载原文件到内容寻址 blob，并生成静态 WebP 缩略；
  结果按 `custom_emoji_id` 缓存在 `custom_emojis` 表（status/blob/thumb/mime）。
- 前端 `RichText` 用 `<img src="/api/custom-emoji/{id}">` 渲染；失败回退原 emoji 字符。
- 记录 `sticker_emoji` 与所属 sticker set（可选扩展列）仍为后续增强。

### 5.4 前端渲染策略

- 统一通过 `/media/{id}` 返回，响应头带 `Content-Type` 与 `Content-Disposition: inline`。
- 根据 `sticker_format` 选择 `<img>`/`<video>`；TGS 一律用转码后的 WebP。
- 聊天流中贴纸按原始尺寸适配，懒加载。

### 5.5 相册（media_group）

- Bot 对相册每条分别推送 update（共享 `media_group_id`）；入库前按 `media_group_id` 缓冲合并为一条消息。
- caption/entities 取首条（Telegram 仅在首条带 caption）；media 按 `message_id` 排序。
- 单个媒体下载失败只标记该 media `failed`，不影响同组其它媒体。
- 实现细节与能力边界见 `docs/12`。

## 6. PDF 与失败清理

- 文档 MIME 为 `application/pdf` 且无 Telegram 缩略图时，用 `pypdfium2` 渲染首页为 WebP（`thumb_max_px` 限制）。

- 下载失败重试（指数退避，最多 `max_attempts`，默认 5）。
- 临时文件清理：worker 每 10 分钟按 `tmp_ttl_hours` 清理过期文件；`vaultpup media gc --tmp` 可手动清空全部。
- 磁盘配额 `max_disk_mb` 达阈值阻止新下载并标记 failed：已实现（不删除已有文件）。
- 孤儿 blob 清理（无 media 引用的 sha256）：已实现 `vaultpup media gc --orphans [--dry-run]`。

## 7. 资源与性能

| 参数 | 现状 | 说明 |
|---|---|---|
| `max_file_size_mb` | 已实现 | 下载后、入库前校验；0=不额外限制（仍受 Local Bot API 2000MB 约束）；超限标记 failed |
| `thumb_max_px` | 已实现 | 传给图片/视频缩略图生成（配置/环境变量，默认 512） |
| `sticker_format` | 已实现 | TGS 产物目标 `webp`/`gif` |
| `download_concurrency` | 已实现 | 下载并发上限（默认 3） |
| `transcode_concurrency` | 已实现 | 缩略图/转码并发上限（默认 2） |
| `tmp_ttl_hours` | 已实现 | 临时文件保留时长（默认 24h） |
| `mask_all_media` | 已实现 | 始终遮罩图片/视频（默认关闭；关闭时跟随消息 spoiler） |
| `ffmpeg_threads` | 已实现 | ffmpeg `-threads`；0=自动 |
| `job_timeout_seconds` | 已实现 | 下载/转码任务超时；0=不限，超时标记 failed |
| PDF 缩略图 | 已实现 | `pypdfium2` 渲染首页；加密/损坏文件跳过 |

> 缩略图优先使用 Bot API 的 `thumbnail.file_id`（已实现）；照片无独立 thumbnail 时本地生成。
> 单文件上限最终受 Local Bot API 2000MB 约束。

## 8. 安全

- 媒体仅通过鉴权路由访问，禁止直接暴露 `/data/media`。
- 文件名清洗，禁止路径穿越（使用内容寻址路径，不接受用户文件名作为路径）。
- 上传/下载仅允许白名单 MIME 渲染，未知类型统一 `application/octet-stream` 下载。

## 9. 防剧透（Spoiler）

Telegram 允许把媒体标记为“剧透”（spoiler），VaultPup 在归档与展示两层保留该语义：

- **采集**：Bot API 读取 `Message.has_media_spoiler`；归一化写入 `MediaRef.has_spoiler` → `media.has_spoiler`。
- **存储**：`media.has_spoiler` 布尔列（默认 0），与文件本体无关，仅作展示提示。
- **展示**：前端 `<SpoilerMedia>` 对 `has_spoiler` 媒体默认施加 `blur(22px)` 遮罩并叠加「点击显示」提示；
  点击/回车/空格解除遮罩并恢复清晰（`prefers-reduced-motion` 时不做过渡）。
- **全局遮罩**：设置 → 媒体可开启 `mask_all_media`。开启后所有 `photo`/`video`/`animation`/`video_note`/`sticker`
  即使没有 `has_spoiler` 也默认遮罩；关闭时仍按消息自身 spoiler 标记。头像和文件预览不受影响。
- **边界**：遮罩是**客户端 UX**，不是访问控制——媒体接口仍需登录鉴权；因此遮罩不承担保密职责。
- 多图相册：spoiler 以单个媒体为单位存储，允许同一相册中部分遮罩、部分正常显示。

## 10. 实现现状（Bot-only）

已落地：Bot 消息入库 → 每个媒体入队 `download` → worker 取 Local Bot API 绝对 `file_path`（或测试用
`local_path`）→ `blobs/<sha256>` 内容寻址去重 → 图片/视频缩略图、TGS→WebP → 标记 `ready` →
WebSocket 推送前端；任务页展示统计并支持重试失败项。队列使用 `locked_until` 租约与 `dedup_key` 去重。

待补（**计划**）：大文件真机压测、进程级并发池、HEIC 实测。
