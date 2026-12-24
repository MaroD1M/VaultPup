# 运维手册

## 1. 进程与健康

单容器内 supervisord 守护主进程 `uvicorn`（8080）；Local Bot API Server（8081，仅内部）由应用
按数据库中的凭据**托管为子进程**，可热重启（改设置无需重启容器）。
同一时间仅运行一个 Bot；可在设置中更换 Bot Token / API 凭据（热重启 bot-api，历史归档保留，新消息由新 Bot 接收）。

```bash
docker compose ps
docker compose logs -f vaultpup
curl -fsS http://127.0.0.1:8080/healthz
# {"status":"ok","db":true,"bot_api":true}
```

健康检查项：数据库连通（`db`）、worker 独立心跳（`worker`）、Local Bot API 子进程/回退状态（`bot_api`/`bot_api_ok`）；数据库异常或已引导但 worker 失活时 `/healthz` 返回 503，其余状态在 JSON 中标记 `degraded`。

### 1.1 日志

容器内的 `log-tail` 进程会把下列文件持续 tail 到容器 stdout/stderr，因此 `docker compose logs -f vaultpup`
与群晖 Container Manager 的「日志」页可见：

- 应用/uvicorn：`/data/logs/uvicorn.log`（stderr 一并重定向；supervisord 按 10MB × 5 轮转）；
- supervisord：`/data/logs/supervisord.log`；
- Local Bot API：`/data/logs/bot-api.log`；设置页「连接测试」会显示最近错误及该路径。
- 设置页「关于」→ 日志可只读查看 uvicorn（`app` 为同文件别名）/bot-api/supervisord 最近 300 行，敏感凭据已脱敏。
- bot-api 退出时应用日志会出现 `bot_api_exited`，包含返回码与脱敏后的错误摘要。
- bot-api 意外退出会按 5–60s 退避自动重启；凭据/格式/代理配置错误不重启。
- 数据库自检：`docker compose exec vaultpup vaultpup db check`（integrity_check + foreign_key_check）。
- 备份校验：设置页「备份」可逐项校验（加密备份需密码），或 `docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE=... vaultpup backup verify /data/backups/<name>.tar.gz[.enc]`。
- 恢复：设置页「备份」→恢复，先展示预检（加密标记、完整性、冲突、磁盘、热恢复阻塞）并轮询进度；恢复期间进入全局维护模式，业务请求返回 503，`/healthz` 保持 200；成功后按提示重启容器。命令行恢复必须先停止容器。
- `/healthz` 额外返回 `worker_last_seen` 与 `disk{total,free}`。

#### 1.1.1 群晖 Container Manager 日志为空

群晖 Container Manager 的「日志」页只读 Docker 的 stdout/stderr，且依赖 Docker 日志驱动。镜像内 `log-tail`
使用 `tail -n 50 -F` 从 `/data/logs/*.log` 读取并以 `/dev/fd/1`、`/dev/fd/2` 输出（`maxbytes=0`），启动后
应先在日志页看到最近 50 行，再持续追加。排查顺序：

```bash
# 1) 直接从 Docker 取日志，绕过 Container Manager UI
sudo docker logs --tail 200 -f <容器名或ID>

# 2) 查看日志驱动与落盘路径；Driver 应为 json-file（或群晖支持的 db）
sudo docker inspect --format '{{.HostConfig.LogConfig.Type}}' <容器名或ID>
sudo docker inspect --format '{{.LogPath}}' <容器名或ID>
```

- Container Manager 需要受支持的日志驱动（通常为 `json-file`，部分群晖版本为 `db`）；若为 `none`、`syslog`、
  `journald` 等外部驱动，UI 可能没有日志可显示。
- 某些 `docker-compose.yml` 自定义 `logging`（如 `driver: none`、第三方 driver 或 `log-opts` 限制）会隐藏日志；
  临时移除自定义 `logging` 或改为 `json-file` 后重建容器。
- 升级镜像后必须重启/重建容器（`docker compose up -d --force-recreate`）才会加载新的 `supervisord.conf`；
  仅 `docker compose restart` 有时仍沿用旧容器配置。
- 若 `docker logs` 正常而 UI 为空，通常是 Container Manager 或日志驱动问题；若 `docker logs` 也为空，直接读取
  宿主机挂载目录下的 `data/logs/{uvicorn,bot-api,supervisord}.log`，或在应用「关于 → 日志」中查看。
- `docker inspect` 显示 `LogPath` 为空且 Driver 为 `none` 时，说明该容器根本没有保存日志，需调整部署配置后重建。

## 2. 目录与持久化

```
/data/
├── db/vaultpup.db        # SQLite（唯一数据库）
├── media/{blobs,thumbs,stickers,tmp}
├── local/               # 本地回复与本地会话附件
├── profile/avatars/     # 登录账户头像
├── profile/wallpapers/  # 自定义聊天背景图图库
├── encryption.key       # 加密密钥（务必与备份同存）
├── logs/
└── backups/
```

`docker-compose.yml` 将宿主机 `./data` 挂到 `/data`。**不要**把 `data/` 提交到版本库。

## 3. 备份与恢复（SQLite）

```bash
# 创建普通备份（默认 /data/backups/vaultpup-<UTC>.tar.gz）
docker compose exec vaultpup vaultpup backup create
docker compose exec vaultpup vaultpup backup create /data/backups/custom.tar.gz

# Bot 内：私聊 bot 发送 /backup 查看状态，/backup create 二次确认后创建备份（已配置自动备份密码时自动加密）

# 恢复（默认目标 /data；默认拒绝覆盖已有同名文件，需显式 --force）
docker compose exec vaultpup vaultpup backup restore /data/backups/<file>.tar.gz
docker compose exec vaultpup vaultpup backup restore /data/backups/<file>.tar.gz --target /data-restore
```

- 归档内容：SQLite `VACUUM INTO` 一致性快照 `db/vaultpup.db`、`media/`、`local/`、`profile/`、
  `encryption.key`（存在时）、`config/sanitized.json`、`manifest.json`。
- 恢复会校验成员路径，拒绝绝对路径/`..`/链接/特殊文件；先解到临时目录再复制。
- 备份列表、预检与保留清理同时识别 `.tar.gz` 与 `.tar.gz.enc`。
- 运行镜像未预装 `sqlite3` CLI；如需手动快照可在宿主机执行 `VACUUM INTO`。

### 3.1 可选加密备份（流式 AES-GCM）

- 设置页「备份」的密码框留空即创建普通 `.tar.gz`；填写密码则生成 `.tar.gz.enc`。
- 加密使用 PBKDF2-SHA256 派生密钥，AES-GCM 按块加密（不会把整个归档读入内存）；
  文件头部含 magic/version/KDF 参数/salt/nonce，并带密码校验值，错误密码与损坏归档会分别报错。
- 密码只随创建/校验/恢复请求提交，不写日志、审计、URL 或 manifest；创建后前端立即清空输入框。
- 自动备份默认不加密；设置页「备份 → 自动备份密码」可保存 `backup_passphrase`（机密加密入库），保存后定时/手动/Bot 备份默认自动加密为 `.tar.gz.enc`。

命令行加密备份（先用 `read -s` 读入密码，避免明文进入 shell 历史）：

```bash
read -rs VAULTPUP_BACKUP_PASSPHRASE && export VAULTPUP_BACKUP_PASSPHRASE
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="$VAULTPUP_BACKUP_PASSPHRASE" vaultpup \
  vaultpup backup create /data/backups/custom.tar.gz.enc
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="$VAULTPUP_BACKUP_PASSPHRASE" vaultpup \
  vaultpup backup verify /data/backups/custom.tar.gz.enc
unset VAULTPUP_BACKUP_PASSPHRASE
```

校验/恢复加密备份必须提供密码；Web 端会在预检时要求输入。旧 `.tar.gz` 无需密码，完全兼容。

### 3.2 恢复预检与进度

- Web 端点击「恢复」后先调用 `POST /api/backup/preflight`，展示归档大小、是否加密、完整性校验结果、
  将被覆盖的冲突文件数、磁盘剩余、以及热恢复阻塞项；确认后才执行恢复。
- 存在热恢复阻塞项（如多 worker、`VAULTPUP_DISABLE_HOT_RESTORE`）时拒绝在线恢复，请停止容器后用 CLI
  `vaultpup backup restore` 维护模式恢复。
- 恢复过程通过 `GET /api/backup/restore/status` 轮询内存状态：
  `stop` → `verify` → `staging` → `restore` → `done`（失败为 `error`）。
  恢复失败会自动回滚数据库/媒体/密钥到操作前状态。
- 恢复成功会先创建安全备份，仍需按提示重启容器以重新加载数据库。

### 3.3 失败告警与恢复演练

- 定时备份失败会记录 `last_backup_error`，保留上次成功时间 `last_backup_at`；
  设置页「备份」会显示最近失败原因与上次成功时间，成功后自动清除错误。
- 建议：每日备份、加密后异地保存、定期恢复演练（`encryption.key` 必须同备份妥善保存）。

恢复演练步骤（不影响生产数据）：

```bash
# 1) 创建一份加密演练备份
read -rs VAULTPUP_BACKUP_PASSPHRASE && export VAULTPUP_BACKUP_PASSPHRASE
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="$VAULTPUP_BACKUP_PASSPHRASE" vaultpup \
  vaultpup backup create /data/backups/drill.tar.gz.enc

# 2) 校验（错误密码应失败，正确密码应返回 integrity=ok）
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="wrong" vaultpup \
  vaultpup backup verify /data/backups/drill.tar.gz.enc || echo "expected failure"
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="$VAULTPUP_BACKUP_PASSPHRASE" vaultpup \
  vaultpup backup verify /data/backups/drill.tar.gz.enc

# 3) 恢复到独立目录，避免覆盖生产数据
docker compose exec -e VAULTPUP_BACKUP_PASSPHRASE="$VAULTPUP_BACKUP_PASSPHRASE" vaultpup \
  vaultpup backup restore /data/backups/drill.tar.gz.enc --target /tmp/vaultpup-drill --force

# 4) 打开恢复出的数据库确认可读，随后删除演练目录
docker compose exec vaultpup python -c "import sqlite3; print(sqlite3.connect('/tmp/vaultpup-drill/db/vaultpup.db').execute('PRAGMA integrity_check').fetchone()[0])"
docker compose exec vaultpup rm -rf /tmp/vaultpup-drill /data/backups/drill.tar.gz.enc
unset VAULTPUP_BACKUP_PASSPHRASE
```

或使用 Web 端：预检显示 `encrypted=true` 且完整性 `ok` 后执行恢复，观察进度到 `done`，再重启容器。

> 密码丢失后果：加密备份无法解密，也没有后门；只能使用其他已知密码的备份或普通 `.tar.gz`。
> 请将密码与备份分开安全保管，并在演练中验证密码可用。

## 4. 导出

```bash
docker compose exec vaultpup vaultpup db export --json /data/backups/export.json
docker compose exec vaultpup vaultpup db export --html /data/backups/export.html
docker compose exec vaultpup vaultpup db export --package /data/backups/export.zip
docker compose exec vaultpup vaultpup db export --stickers /data/backups/stickers.zip
docker compose exec vaultpup vaultpup db export --stickers /data/backups/stickers-gif.zip --gif
```

- JSON 含消息与媒体元数据；HTML 为自包含只读页（文本已转义）。
- `--package` 生成 ZIP：`export.json`、`export.html`（相对媒体路径）、`media/<id>.<ext>` 与 `manifest.json`；
  缺失/未就绪媒体会跳过并在 manifest 计数。
- 仅打包 `status=ready` 且文件存在的媒体；文件名由媒体 id/扩展名生成，不使用用户文件名。
- `--stickers` 仅导出 ready 贴纸；`--gif` 尝试 webm/webp/tgs→GIF，工具缺失时回退原文件并在 manifest 计数。
- `vaultpup db import --json FILE` / `--package FILE`：导入消息与媒体；去重、逐条容错。
- 定时备份：设置页「备份」可配置间隔与保留数；runtime 每 60s 检查执行。

## 5. 升级

```bash
git pull
docker compose build --pull
docker compose up -d
docker compose exec vaultpup vaultpup db upgrade   # 或启动时自动
```

- 升级前**先备份**；数据库迁移只前进不回滚，必要时用备份恢复。
- 已内置 Alembic `0001_initial` 与启动桥接：空库 `upgrade head`；旧库（无 `alembic_version`）会先
  `create_all` + 幂等补列/索引再 `stamp head`；已有版本执行 `upgrade head`。
- 无 `alembic.ini` 的旧镜像仍回退 `create_all + 补列/索引`；无论哪条路径都建议先备份。
- 回滚：切回旧镜像 + 用对应备份恢复。

## 6. 数据库维护

### SQLite

`sqlite3` CLI 未随镜像安装，可在宿主机执行：

```bash
sqlite3 /path/to/data/db/vaultpup.db "PRAGMA integrity_check;"
sqlite3 /path/to/data/db/vaultpup.db "VACUUM;"
```

> `vaultpup db check` 已实现（integrity_check + foreign_key_check）。

## 7. 磁盘与清理

- 监控 `/data` 使用率；`max_disk_mb` 达到阈值会阻止新下载并标记 media failed（不删除已有文件）。
- 清理临时文件：`vaultpup media gc --tmp` 已实现（会清理 `media/tmp` 下所有内容，暂无 >24h 过滤）。
- 清理孤儿 blob（无引用）：`vaultpup media gc --orphans --dry-run` 先预览，确认后 `--orphans` 删除；
  仅处理 `media/blobs/*`，不影响被 `media.sha256` 引用的文件。

## 8. 故障排查

| 症状 | 排查 |
|---|---|
| 大文件失败 | 确认 bot 走的是 `127.0.0.1:8081` 且 `bot_api.local=true`（上限 2000MB）；查看日志 `local bot api` |
| 贴纸不显示 | 检查 `tgs` 转码日志、`rlottie` 是否加载；看 `media/stickers/` |
| `429 retry_after` | Bot API 限流；等待 `retry_after` 秒并自动退避，勿频繁手动重试 |
| DB 锁 | SQLite 确保单写队列 + WAL；减少并发，必要时错峰重试 |
| 端口占用 | 改 `web.port`；8081 仅内部，冲突时改 `bot_api.port` |
| 内存高 | 下载/转码并发、`ffmpeg_threads`、`job_timeout_seconds` 已可配置；进程级池为计划 |
| 配代理后 bot 连不上 Telegram | 确认镜像有 `proxychains4`、代理 URL/认证可用；看 bot-api 日志；代理失败时不会静默直连 |

### 8.1 连接方式（长轮询 / Webhook）

- 默认**长轮询**，无需公网入口。
- 可选 Webhook：需公网 HTTPS 域名与 TLS；调用 `setWebhook` 后由 Telegram 推送更新（计划支持）。

### 8.2 应用内代理

- 设置页 Telegram 区块可配置 `socks4/socks5/socks5h/http/https` 代理（可带账号密码），保存后热重启 bot-api。
- 实现：`proxychains4` 包裹 `telegram-bot-api`，仅其 Telegram 出站走代理；应用↔`127.0.0.1` 直连。
- 需要镜像含 `proxychains4`；代理 URL 加密入库，生成的 `/data/bot-api/proxychains.conf` 为 0600 明文。
- 该方式为实验性；若不稳定，改用网络层 VPN/透明代理或就近部署 bot-api。
- 二者不共存；切换时先删除另一方式的配置。

## 9. 安全运维

- 前置 Caddy/Nginx 做 HTTPS，仅暴露 8080。
- 公开分享/收集接口按来源 IP 限流；反代与容器不在同一回环地址时，按 `.env.example` 设置可信 `FORWARDED_ALLOW_IPS`（如 `127.0.0.1,::1,172.18.0.1`），勿使用 `*`，否则所有访客可能共用代理 IP 限流额度。
- 修改默认密码。
- 定期 `pip-audit` / 镜像漏洞扫描。
- 日志脱敏检查：确保 token/密码未入日志；uvicorn/bot-api 日志分别在 `/data/logs/uvicorn.log`、`/data/logs/bot-api.log`；设置页可站内只读查看 uvicorn/bot-api/supervisord 最近日志。

## 10. 监控建议

- `/healthz` 探活（Docker healthcheck 已内置）。
- 指标（后续可加 Prometheus）：下载队列长度、失败率、429/限流次数、磁盘用量。
- 告警：磁盘 >85%、连续下载失败、Local Bot API 不可达。
