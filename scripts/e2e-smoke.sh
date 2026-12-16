#!/usr/bin/env bash
# VaultPup Playwright E2E smoke（临时数据目录，不污染现有 /data）。
#
# 用法:
#   bash scripts/e2e-smoke.sh
#   bash scripts/e2e-smoke.sh --keep --timeout 40
#   VAULTPUP_PYTHON=/path/to/python bash scripts/e2e-smoke.sh
#
# 依赖 Python playwright 与 Chromium：
#   python3 -m pip install playwright
#   python3 -m playwright install --with-deps chromium
# 若 frontend/dist 不存在，脚本会尝试 npm ci && npm run build。
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

PY="${VAULTPUP_PYTHON:-python3}"

if ! "${PY}" -c "import playwright" >/dev/null 2>&1; then
    printf '[FAIL] 当前 Python 未安装 playwright：%s\n' "${PY}" >&2
    printf '       请执行: %s -m pip install playwright\n' "${PY}" >&2
    printf '               %s -m playwright install --with-deps chromium\n' "${PY}" >&2
    exit 2
fi

export PYTHONPATH="${REPO_ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
exec "${PY}" "${REPO_ROOT}/e2e/smoke.py" "$@"
