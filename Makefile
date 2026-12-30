SHELL := /bin/bash
COMPOSE := docker compose

VENV ?= .venv
PYTHON ?= $(VENV)/bin/python
PIP ?= $(PYTHON) -m pip
NPM ?= npm
FRONTEND := frontend

.PHONY: help install install-backend install-frontend \
	build frontend-build compile test check verify lint fmt type \
	visual visual-update hero docs-screenshots docs-html \
	docker-build image up down logs ps shell db-upgrade db-check backup \
	clean clean-local

help:
	@echo "VaultPup targets:"
	@echo "  make install        # 创建 .venv 并安装后端 [dev] + 前端依赖"
	@echo "  make build          # 构建前端 (frontend/dist)"
	@echo "  make test           # 运行后端 pytest"
	@echo "  make check          # compile + pytest + 前端构建"
	@echo "  make verify         # 运行 scripts/verify-local.sh 本地预检"
	@echo "  make lint fmt type  # ruff / mypy（需已安装 dev 依赖）"
	@echo "  make visual         # 像素 + ARIA/键盘回归（需 Playwright）"
	@echo "  make visual-update  # 有意更新视觉基线"
	@echo "  make docs-screenshots # 重新生成 README/docs/screenshots 预览图"
	@echo "  make docs-html      # 生成离线可读文档页 (frontend/public/docs)"
	@echo "  make hero           # 重新生成 README 静态/动态横幅"
	@echo "  make docker-build   # 构建 Docker 镜像 (docker compose build)"
	@echo "  make up down logs ps shell"
	@echo "  make db-upgrade     # 迁移数据库"
	@echo "  make db-check       # integrity_check + foreign_key_check"
	@echo "  make backup         # 备份数据"
	@echo "  make clean          # 停止并删除容器/卷"
	@echo "  make clean-local    # 清理本地缓存与构建产物"

install: install-backend install-frontend

install-backend:
	@test -x "$(PYTHON)" || python3 -m venv "$(VENV)"
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"

install-frontend:
	@if [ -f "$(FRONTEND)/package-lock.json" ]; then \
		$(NPM) --prefix "$(FRONTEND)" ci; \
	else \
		$(NPM) --prefix "$(FRONTEND)" install; \
	fi

build: frontend-build

frontend-build:
	$(NPM) --prefix "$(FRONTEND)" run build

compile:
	$(PYTHON) -m compileall -q src tests

test:
	PYTHONPATH=src $(PYTHON) -m pytest -q

check: compile test build

verify:
	bash scripts/verify-local.sh

lint:
	$(PYTHON) -m ruff check src tests

fmt:
	$(PYTHON) -m ruff format src tests

type:
	$(PYTHON) -m mypy src

visual:
	VAULTPUP_PYTHON=$(PYTHON) bash scripts/visual-regression.sh

visual-update:
	VAULTPUP_PYTHON=$(PYTHON) bash scripts/visual-regression.sh --update

docs-screenshots:
	$(PYTHON) scripts/render-docs-screenshots.py

docs-html:
	python3 scripts/render-docs-html.py

hero:
	$(PYTHON) scripts/render-hero.py

docker-build:
	$(COMPOSE) build

image: docker-build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f vaultpup

ps:
	$(COMPOSE) ps

shell:
	$(COMPOSE) exec vaultpup bash

db-upgrade:
	$(COMPOSE) exec vaultpup vaultpup db upgrade

db-check:
	$(COMPOSE) exec vaultpup vaultpup db check

backup:
	$(COMPOSE) exec vaultpup vaultpup backup create

clean:
	$(COMPOSE) down -v

clean-local:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache .mypy_cache frontend/dist
