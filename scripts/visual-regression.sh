#!/usr/bin/env bash
# Pixel + ARIA visual regression (fixed synthetic data, Playwright Chromium).
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

PY="${VAULTPUP_PYTHON:-python3}"
if ! "${PY}" -c "import playwright, PIL" >/dev/null 2>&1; then
    printf '[FAIL] 需要 Python playwright 与 Pillow：%s\n' "${PY}" >&2
    printf '       %s -m pip install playwright pillow\n' "${PY}" >&2
    printf '       %s -m playwright install --with-deps chromium\n' "${PY}" >&2
    exit 2
fi

export PYTHONPATH="${REPO_ROOT}/src:${REPO_ROOT}/e2e${PYTHONPATH:+:${PYTHONPATH}}"
exec "${PY}" "${REPO_ROOT}/e2e/visual_regression.py" "$@"
