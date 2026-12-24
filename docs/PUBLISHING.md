# 发布与镜像构建

## 1. 发布前检查

- [ ] 清理本地缓存/数据：`make clean-local`；确认没有 `data/`、`.env`、`*.db`、`encryption.key`、媒体、代理配置。
- [ ] 机密扫描：`grep -rniE "bot_token|api_hash|password|BEGIN (RSA|OPENSSH)"`，确认只有示例/测试占位。
- [ ] 版本一致：`pyproject.toml`、`src/vaultpup/__init__.py`、`frontend/package.json`、`CHANGELOG.md`、`web/app.py`。
- [ ] 全量验证：`make check`（compile + pytest + 前端构建）、ruff、mypy、pip-audit 与 `scripts/verify-local.sh`。
- [ ] Docker 实机构建与首次启动验证（本环境无 Docker 时无法替代）。
- [ ] 确认 `BOT_API_REF`（当前默认固定 `5df614c91dab8662cfbb24a501ec89949fdcfebb`；如需升级再改）。
- [ ] 截图隐私：所有 README/docs 示例图来自合成 demo 数据；`make docs-screenshots` 重新生成 `docs/screenshots/*`（横幅用 `make hero`），`make visual-update` 只更新 `e2e/visual-baseline/*`；逐张确认没有真实 Telegram ID、用户名、Bot/API 凭据、NAS 路径、IP、域名、聊天内容或文件名；移除图片元数据。
- [ ] 日志/截图自检：确认没有把 `data/logs`、SQLite 备份、`encryption.key`、代理配置或设置导出文件带入镜像/仓库。
- [ ] 主题回归：浅色/深色、桌面/移动端、`prefers-reduced-motion` 各检查一次。

## 2. 本地构建镜像

```bash
docker buildx build \
  --platform linux/amd64 \
  --build-arg BOT_API_REF=5df614c91dab8662cfbb24a501ec89949fdcfebb \
  -t vaultpup:0.1.2 \
  --load .
```

- 群晖 `uname -m` 为 `x86_64` → `linux/amd64`；`aarch64/armv8l` → `linux/arm64`。
- 在 Apple Silicon 上构建 amd64 会走 QEMU，TDLib 编译很慢，建议 x86_64 Linux 构建。
- 构建需要访问 GitHub/apt/npm/pip；镜像体量较大，预留数 GB 磁盘。

导出/导入：

```bash
docker save vaultpup:0.1.2 | gzip > vaultpup-0.1.2-amd64.tar.gz
# 群晖 SSH：
sudo docker load -i /volume1/docker/vaultpup/vaultpup-0.1.2-amd64.tar.gz
```

## 3. GitHub Actions 构建（GHCR）

`.github/workflows/docker.yml`：

- 触发：推送 `v*` 标签，或手动 `workflow_dispatch`。
- 产物：`ghcr.io/<owner>/<repo>:<semver>`、`latest`（标签构建）、`sha-*`。
- 默认 `linux/amd64`；手动触发时可填 `linux/amd64,linux/arm64`（arm64 很慢）。
- 可选仓库变量 `BOT_API_REF` 固定 bot-api 提交。

发布步骤：

```bash
git tag v0.1.2
git push origin v0.1.2
```

GitHub Actions 构建完成后，在群晖：

```bash
sudo docker pull ghcr.io/<owner>/<repo>:0.1.2
# 或公开包无需登录；私有包先 docker login ghcr.io
VAULTPUP_IMAGE=ghcr.io/<owner>/<repo>:0.1.2 \
  sudo -E docker compose -f docker-compose.nas.yml up -d
```

或使用本地导出镜像：

```bash
VAULTPUP_IMAGE=vaultpup:0.1.2 \
  sudo -E docker compose -f docker-compose.nas.yml up -d
```

## 4. 群晖部署要点

- `docker-compose.nas.yml` 不含 `build`，避免 NAS 误构建；显式使用 bridge 网络并挂载 `/data` 持久化。
- bridge 下容器访问宿主机代理请使用 NAS 局域网 IP；`127.0.0.1` 指向容器自身。
- 首次访问 `http://<NAS_IP>:8080/setup`，令牌见宿主机数据目录 `SETUP_TOKEN` 或 `docker exec vaultpup cat /data/SETUP_TOKEN`。
- 升级：拉取新标签/导入新镜像 → `docker compose -f docker-compose.nas.yml up -d`；先备份 `/data`。
- 日志：容器内 `log-tail` 以 `tail -n 50 -F` 将 `/data/logs/{uvicorn,bot-api,supervisord}.log` 转发到
  `/dev/fd/1`、`/dev/fd/2`（`maxbytes=0`，避免 `/dev/stdout` 在部分环境下的 invalid seek）。Container Manager
  的「日志」页只读 Docker 日志，需使用受支持的 `json-file`/`db` 驱动；自定义 `logging` 配置可能隐藏日志。
  升级后需重启或重建容器加载新镜像。若仍为空，用 `docker logs` 与
  `docker inspect --format '{{.HostConfig.LogConfig.Type}} {{.LogPath}}' <容器>` 排查，或直接查看宿主机
  `data/logs/*.log`、应用「关于 → 日志」（uvicorn/`app` 为同一文件）。
- 反向代理：仅暴露 8080，HTTPS 终结在 Caddy/Nginx；确保 `X-Forwarded-Proto` 正确（CSRF Secure Cookie）。



## 5. 回滚

- 切回旧镜像标签（`VAULTPUP_IMAGE=...`）。
- 数据回滚使用 `/data/backups` 中的 SQLite 备份；确认 `encryption.key` 与备份同源。
