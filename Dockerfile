# VaultPup 单镜像：Vue SPA + 应用 + Local Bot API Server + ffmpeg + rlottie
# 多阶段构建；运行期不含 Node。

# ---------- Stage 1: 构建 telegram-bot-api ----------
FROM debian:bookworm-slim AS botapi
ARG BOT_API_REF=5df614c91dab8662cfbb24a501ec89949fdcfebb
RUN apt-get update && apt-get install -y --no-install-recommends \
        git cmake g++ make gperf ca-certificates \
        zlib1g-dev libssl-dev libc++-dev libc++abi-dev \
    && rm -rf /var/lib/apt/lists/*
RUN git init /src \
    && cd /src \
    && git remote add origin https://github.com/tdlib/telegram-bot-api.git \
    && git fetch --depth 1 origin "${BOT_API_REF}" \
    && git checkout --detach FETCH_HEAD
WORKDIR /src
RUN git submodule update --init --recursive --depth 1 \
    && mkdir build && cd build \
    && cmake -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX:PATH=/usr/local .. \
    && cmake --build . --target install -j"$(nproc)"

# ---------- Stage 2: 构建前端 SPA ----------
FROM node:22-alpine AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- Stage 3: 运行镜像 ----------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    VAULTPUP_DATA_DIR=/data \
    VAULTPUP_FRONTEND_DIST=/app/frontend/dist

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg curl ca-certificates tini supervisor proxychains4 \
        zlib1g libssl3 libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=botapi /usr/local/bin/telegram-bot-api /usr/local/bin/telegram-bot-api

WORKDIR /app

# 后端依赖：使用 CI 测试通过的锁定版本，保证镜像可重现
COPY pyproject.toml README.md LICENSE THIRD_PARTY_NOTICES.md requirements.lock ./
COPY licenses ./licenses
COPY src ./src
RUN pip install --upgrade pip \
    && pip install -r requirements.lock \
    && pip install . --no-deps

# 运行期资源
COPY config ./config
COPY deploy ./deploy
COPY alembic.ini ./
COPY alembic ./alembic
COPY --from=frontend /fe/dist /app/frontend/dist
RUN chmod +x deploy/entrypoint.sh \
    && mkdir -p /data/db /data/media /data/logs /data/backups /data/bot-api

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8080/healthz || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/deploy/entrypoint.sh"]
CMD ["supervisord", "-c", "/app/deploy/supervisord.conf"]
