"""结构化日志配置（脱敏由调用方负责，不得记录 token/手机号/session）。"""

from __future__ import annotations

import logging as _stdlib_logging

import structlog

SENSITIVE_KEYS = {
    "token",
    "bot_token",
    "password",
    "api_hash",
    "phone",
    "session",
    "session_secret",
    "setup_token",
    "proxy_url",
    "admin_password_hash",
    "passphrase",
    "authorization",
}


def _scrub(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: ("***" if str(key).lower() in SENSITIVE_KEYS else _scrub(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _redact(_: object, __: str, event_dict: dict) -> dict:
    for key in list(event_dict):
        if key.lower() in SENSITIVE_KEYS:
            event_dict[key] = "***"
        else:
            event_dict[key] = _scrub(event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    _stdlib_logging.basicConfig(format="%(message)s", level=getattr(_stdlib_logging, level.upper(), _stdlib_logging.INFO))
    renderer = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _redact,  # type: ignore[list-item]
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(_stdlib_logging, level.upper(), _stdlib_logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "vaultpup") -> structlog.BoundLogger:
    return structlog.get_logger(name)
