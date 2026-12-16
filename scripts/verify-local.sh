#!/usr/bin/env bash
# VaultPup 本地预检脚本（不启动长驻服务，除 npm 安装/构建外不访问网络）。
#
# 用法:
#   bash scripts/verify-local.sh
#   VAULTPUP_VENV=/path/to/venv bash scripts/verify-local.sh
#   VAULTPUP_PYTHON=/path/to/python bash scripts/verify-local.sh
#   VAULTPUP_SKIP_FRONTEND=1 bash scripts/verify-local.sh
#
# 说明:
#   - VAULTPUP_PYTHON 优先于 VAULTPUP_VENV；两者都未设置时使用 python3。
#   - VAULTPUP_SKIP_FRONTEND=1 可跳过 npm install / npm run build（仍会检查 dist）。
#   - 本脚本只做本地可重复检查，不代表 Docker / 真实 Telegram 已验证。
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

if [[ -n "${VAULTPUP_PYTHON:-}" ]]; then
    PY="${VAULTPUP_PYTHON}"
elif [[ -n "${VAULTPUP_VENV:-}" ]]; then
    PY="${VAULTPUP_VENV}/bin/python"
else
    PY="python3"
fi

FAILS=0
WARNINGS=0

section() {
    printf '\n========== %s ==========\n' "$1"
}

ok() {
    printf '[ OK ] %s\n' "$1"
}

skip() {
    printf '[SKIP] %s\n' "$1"
}

warn() {
    printf '[WARN] %s\n' "$1"
    WARNINGS=$((WARNINGS + 1))
}

fail() {
    printf '[FAIL] %s\n' "$1" >&2
    FAILS=$((FAILS + 1))
}

is_true() {
    case "${1,,}" in
        1|true|yes|on) return 0 ;;
        *) return 1 ;;
    esac
}

require_file() {
    if [[ -f "$1" ]]; then
        ok "关键文件存在: $1"
    else
        fail "缺少关键文件: $1"
    fi
}

require_route() {
    local label="$1"
    local pattern="$2"
    if grep -RqsE --include='*.py' "${pattern}" src/vaultpup/web; then
        ok "关键路由存在: ${label}"
    else
        fail "缺少关键路由: ${label} (pattern: ${pattern})"
    fi
}

PY_AVAILABLE=0

section "preflight"
printf 'repo root : %s\n' "${REPO_ROOT}"
printf 'python    : %s\n' "${PY}"

if command -v "${PY}" >/dev/null 2>&1 || [[ -x "${PY}" ]]; then
    if PY_VERSION="$("${PY}" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null)"; then
        PY_AVAILABLE=1
        ok "Python 可用: ${PY_VERSION}"
    else
        fail "Python 无法执行: ${PY}"
    fi
else
    fail "找不到 Python: ${PY}（检查 VAULTPUP_PYTHON / VAULTPUP_VENV）"
fi

require_file "Dockerfile"
require_file "deploy/supervisord.conf"
require_file "docs/09-roadmap.md"
require_file "docs/verification-runbook.md"
require_file "manual/operations.md"

require_route "GET /healthz" '@router\.get\("/healthz"[^)]*\)'
require_route "POST /api/login" '@router\.post\("/login"\)'
require_route "POST /api/setup/verify" '@router\.post\("/verify"\)'
require_route "GET/PUT /api/settings" 'APIRouter\(prefix="/api/settings"'
require_route "GET/PUT /api/access" 'APIRouter\(prefix="/api/access"'
require_route "WebSocket /ws" '@router\.websocket\("/ws"\)'
require_route "GET /api/chats" '@router\.get\("/api/chats"\)'

section "backend"
if [[ "${PY_AVAILABLE}" -eq 1 ]]; then
    if "${PY}" -m compileall -q src tests; then
        ok "compileall: src tests"
    else
        fail "compileall 失败: src tests"
    fi

    if "${PY}" -m pytest --version >/dev/null 2>&1; then
        if PYTHONPATH=src "${PY}" -m pytest -q; then
            ok "pytest: 全部测试通过"
        else
            fail "pytest 失败（查看上方输出）"
        fi
    else
        fail "pytest 不可用: ${PY} 中未安装 pytest。请安装开发依赖，例如: ${PY} -m pip install -e '.[dev]' 或 ${PY} -m pip install pytest pytest-asyncio"
    fi
else
    fail "后端检查跳过：Python 不可用"
fi

section "frontend"
if is_true "${VAULTPUP_SKIP_FRONTEND:-}"; then
    skip "VAULTPUP_SKIP_FRONTEND=1，跳过 npm install / npm run build"
elif ! command -v npm >/dev/null 2>&1; then
    warn "未找到 npm，跳过前端依赖安装与构建（将只检查已有 dist）"
else
    if [[ ! -d frontend/node_modules ]]; then
        if npm --prefix frontend install --no-audit --no-fund; then
            ok "npm install: frontend/node_modules"
        else
            fail "npm install 失败（frontend/）"
        fi
    else
        ok "frontend/node_modules 已存在，跳过 npm install"
    fi

    if npm --prefix frontend run build; then
        ok "npm run build: frontend/dist"
    else
        fail "npm run build 失败（frontend/）"
    fi
fi

require_file "frontend/dist/index.html"

section "summary"
printf 'failures: %d\n' "${FAILS}"
printf 'warnings: %d\n' "${WARNINGS}"

if [[ "${FAILS}" -gt 0 ]]; then
    printf '\n本地预检未通过。请先修复上述 [FAIL]。\n' >&2
    exit 1
fi

printf '\n本地预检通过（已执行项见上）。\n'
printf '若前端显示 [SKIP]/[WARN]，本次未验证前端构建；请勿据此声称前端已构建。\n'
printf '注意：Docker 构建、真实 Telegram/Local Bot API 仍需按\n'
printf '      docs/verification-runbook.md 在实机环境验证，本脚本不会启动服务。\n'
