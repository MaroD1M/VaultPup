"""Alembic 运行环境：复用应用配置与引擎，不在此重复 create_all。

数据库 URL 优先从应用设置（VAULTPUP_* 环境变量 / config.yaml）解析，因此
`alembic upgrade head` 与运行时使用同一个 SQLite 数据库。
"""

from __future__ import annotations

from alembic import context

from vaultpup.db.models import Base
from vaultpup.db.session import get_engine

config = context.config

# 迁移目标元数据：以 ORM 模型为唯一事实来源。
target_metadata = Base.metadata


def _include_object(obj, name, type_, reflected, compare_to) -> bool:
    """autogenerate 时忽略 FTS 影子表与 Alembic 自身的版本表。"""
    if type_ == "table" and name is not None:
        if name == "alembic_version" or name.startswith("messages_fts"):
            return False
    return True


def _engine():
    return get_engine()


def _configure_kwargs() -> dict:
    return {
        "target_metadata": target_metadata,
        "compare_type": True,
        "include_object": _include_object,
        # SQLite 的 ALTER 能力受限；批处理模式让后续迁移更稳妥。
        "render_as_batch": True,
    }


def run_migrations_offline() -> None:
    """离线模式：仅渲染 SQL，不连接数据库。"""
    engine = _engine()
    url = engine.url.render_as_string(hide_password=False)
    context.configure(
        url=url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_configure_kwargs(),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：使用应用引擎的连接执行迁移。"""
    engine = _engine()
    with engine.connect() as connection:
        context.configure(connection=connection, **_configure_kwargs())
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
