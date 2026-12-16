"""配置加载：环境变量（VAULTPUP_*）> config.yaml > 默认值。"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VAULTPUP_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Telegram
    bot_token: str = ""
    api_id: int | None = None
    api_hash: str = ""
    bot_api_base: str = "http://127.0.0.1:8081"

    # Web / security
    web_username: str = "admin"
    web_password: str = ""
    secret_key: str = ""
    tz: str = "UTC"

    # Data / database（仅 SQLite）
    data_dir: Path = Path("/data")
    db_path: Path | None = None

    # Media / performance
    max_file_size_mb: int = 0
    max_disk_mb: int = 0
    tmp_ttl_hours: int = 24
    thumb_max_px: int = 512
    download_concurrency: int = 3
    transcode_concurrency: int = 2
    ffmpeg_threads: int = 0
    job_timeout_seconds: int = 0
    sticker_format: Literal["webp", "gif"] = "webp"

    # Logging
    log_level: str = "INFO"

    @property
    def resolved_db_path(self) -> Path:
        if self.db_path:
            return self.db_path
        return self.data_dir / "db" / "vaultpup.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 优先级从高到低：显式参数 > VAULTPUP_* 环境变量 > .env > config.yaml > 默认值。
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            _YamlSettingsSource(settings_cls),
            file_secret_settings,
        )


# YAML 嵌套 section.key -> Settings 字段的显式映射。未列出的键一律忽略。
_YAML_FIELD_MAP: dict[str, str] = {
    "app.timezone": "tz",
    "app.data_dir": "data_dir",
    "app.secret_key": "secret_key",
    "database.sqlite_path": "db_path",
    "bot.token": "bot_token",
    "bot.api_base": "bot_api_base",
    "bot_api.api_id": "api_id",
    "bot_api.api_hash": "api_hash",
    "media.max_file_size_mb": "max_file_size_mb",
    "media.max_disk_mb": "max_disk_mb",
    "media.tmp_ttl_hours": "tmp_ttl_hours",
    "media.thumb_max_px": "thumb_max_px",
    "media.download_concurrency": "download_concurrency",
    "media.transcode_concurrency": "transcode_concurrency",
    "media.ffmpeg_threads": "ffmpeg_threads",
    "media.job_timeout_seconds": "job_timeout_seconds",
    "media.sticker_format": "sticker_format",
    "logging.level": "log_level",
}


def _config_path() -> Path:
    return Path(os.environ.get("VAULTPUP_CONFIG", "config/config.yaml"))


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        import yaml  # 可选依赖；缺失则忽略
    except ImportError:
        return {}
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return data if isinstance(data, dict) else {}


def _yaml_overrides(raw: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for dotted, field in _YAML_FIELD_MAP.items():
        section, _, key = dotted.partition(".")
        node = raw.get(section)
        if isinstance(node, dict) and key in node:
            value = node[key]
            if value is not None and value != "":
                out[field] = value
    return out


class _YamlSettingsSource(PydanticBaseSettingsSource):
    """把 config.yaml 的嵌套配置转换为 Settings 字段。"""

    def get_field_value(
        self, field: Any, field_name: str
    ) -> tuple[Any, str, bool]:  # pragma: no cover - 由 __call__ 取代
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return _yaml_overrides(_load_yaml(_config_path()))


@lru_cache
def get_settings() -> Settings:
    return Settings()
