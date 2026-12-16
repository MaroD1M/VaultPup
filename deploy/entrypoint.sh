#!/usr/bin/env bash
set -euo pipefail
umask 077

DATA_DIR="${VAULTPUP_DATA_DIR:-/data}"

mkdir -p \
  "${DATA_DIR}/db" \
  "${DATA_DIR}/media/blobs" \
  "${DATA_DIR}/media/thumbs" \
  "${DATA_DIR}/media/stickers" \
  "${DATA_DIR}/media/tmp" \
  "${DATA_DIR}/sessions" \
  "${DATA_DIR}/logs" \
  "${DATA_DIR}/backups" \
  "${DATA_DIR}/bot-api"

# 预创建日志文件，避免 log-tail 启动时目标缺失；已存在文件保持原权限不变。
for name in uvicorn.log bot-api.log supervisord.log; do
  if [ ! -e "${DATA_DIR}/logs/${name}" ]; then
    install -m 0600 /dev/null "${DATA_DIR}/logs/${name}"
  fi
done

# 启动前自动迁移数据库；失败时直接退出，避免服务在旧/半迁移 schema 上运行
if command -v vaultpup >/dev/null 2>&1; then
  if ! vaultpup db upgrade; then
    echo "[entrypoint] db upgrade failed; aborting startup" >&2
    exit 1
  fi
fi

exec "$@"
