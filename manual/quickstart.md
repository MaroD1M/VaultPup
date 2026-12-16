# 快速开始（单镜像 · 无需填写机密）

> 前置：Docker Engine + Docker Compose 的 Linux（amd64/arm64），以及一个 Telegram 账号手机号。
> **无需在 `.env` 里填写任何机密**——所有配置在应用内完成（非机密运行参数可沿用示例默认值）。

## 1. 启动

```bash
git clone <this-repo> vaultpup && cd vaultpup
docker compose up -d
docker compose ps            # 应只有一个容器 vaultpup
```

> `.env` 仅用于可选的非机密参数（如 `VAULTPUP_TZ`、`VAULTPUP_DATA_DIR`）。可先 `cp .env.example .env` 再按需修改；
> 不想改就直接启动。

## 2. 获取一次性安装令牌

首次启动会生成 `SETUP_TOKEN`（防远程抢先初始化）：

```bash
cat ./data/SETUP_TOKEN
# 注：引导期启动日志会输出令牌；也可直接读取文件
```

## 3. 首次引导（/setup）

浏览器打开 `http://<服务器IP>:8080/setup`，输入令牌，按向导填写：

1. **管理员**：用户名 + 强密码。
2. **Telegram（单 Bot）**：Bot Token（@BotFather）、`api_id` / `api_hash`（<https://my.telegram.org/apps>，仅用于自建 Local Bot API）。
   - 保存后应用会**热启动 Local Bot API**，无需重启容器。
   - 同一时间仅运行一个 Bot；之后可在设置中更换 Bot Token / API 凭据（热重启 bot-api，历史归档保留，新消息由新 Bot 接收）。
3. **管理员绑定（可选）**：在设置页填写 Telegram 用户 ID；绑定后给 bot 发 `/start` 可确认。
4. **访问模式**：`personal`（仅自己）/ `allowlist`（白名单）/ `open`（谨慎）。
5. 完成 → 进入应用。

完成后 `SETUP_TOKEN` 自动删除。

## 4. 开始归档

- 把消息**转发给你的 bot**（或直接发给它）→ 出现在聊天流。
- **频道**：先把 bot 设为频道管理员；**群**：需要全部消息时关闭隐私模式或给 bot 管理员权限。
- 未知来源会进入 **设置 → 访问控制 → 待审批**，点击「允许」后开始归档。

## 5. 验证大文件

转发一个 >50MB 的视频（Local Bot API 上限 2000MB）：日志应显示走 Local Bot API（`file_path` 为本地路径），
文件落在 `/data/media/blobs/`，界面可播放。

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| 找不到 SETUP_TOKEN | 查看 `./data/SETUP_TOKEN` 或 `docker exec vaultpup cat /data/SETUP_TOKEN` |
| 8081 端口冲突 | 仅内部使用；通过 `VAULTPUP_BOT_API_BASE` 或 `config.yaml` 的 `bot.api_base` 调整监听地址 |
| bot 收不到消息 | 私聊先 `/start`；群里注意隐私模式/给 bot 发消息权限 |
| 改凭据后不生效 | 保存时应用应热重启 bot-api；必要时 `docker compose restart vaultpup` |
| 贴纸不动 | 首次访问触发转码，稍后刷新 |

## 7. 群晖 / NAS

Container Manager 可直接使用预构建镜像。最小 Compose 只需要镜像、端口和 `/data` 卷：

```yaml
services:
  vaultpup:
    image: ghcr.io/marod1m/vaultpup:0.1.0
    container_name: vaultpup
    restart: unless-stopped
    network_mode: bridge
    stop_grace_period: 30s
    ports:
      - "8080:8080"
    volumes:
      - /volume1/docker/vaultpup/data:/data
```

- 设置页已内置，无需另装数据库。
- 打开 `http://<NAS-IP>:8080/setup`，安装令牌在宿主机 `/volume1/docker/vaultpup/data/SETUP_TOKEN`。
- `VAULTPUP_DATA_DIR`、`VAULTPUP_DB_PATH`、`VAULTPUP_BOT_API_BASE` 可省略；不要删除 `/data`。
- bridge 网络下访问宿主机代理用 NAS 局域网 IP，并确保代理允许局域网连接。
- 建议保留 README 中的 healthcheck 与日志轮转配置，便于 Container Manager 查看状态。
- 如果改了端口映射，`/setup` 使用映射后的宿主机端口。

> 生产环境请加 HTTPS 反向代理，仅暴露 8080，参见 `operations.md`。
> 若要通过环境变量一次性导入凭据并跳过向导：同时提供 `VAULTPUP_BOT_TOKEN`、`VAULTPUP_API_ID`、`VAULTPUP_API_HASH`、`VAULTPUP_WEB_PASSWORD`；不完整则自动回退 `/setup`。
