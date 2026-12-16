"""设置与机密的持久化服务。

- 明文配置 -> settings(key,value)
- 机密（bot_token/api_hash/session 等）-> secrets(key,ciphertext) 加密存储
- 运行期以数据库为准；环境变量仅在缺失时作为兜底/首次导入。
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vaultpup.config import get_settings
from vaultpup.db.models import AppState, Secret, Setting
from vaultpup.db.session import session_scope
from vaultpup.settings.crypto import CryptoBox

ACCESS_MODES = ("personal", "allowlist", "open")
STICKER_FORMATS = ("webp", "gif")

PLAIN_KEYS = {
    "language", "timezone", "theme", "page_size",
    "max_file_size_mb", "access_mode", "admin_tg_id", "ingest_rate_per_min",
    "local_upload_max_files", "local_upload_max_file_mb", "local_upload_max_total_mb",
    "notify_admin_on_ingest",
    "allow_official_fallback",
    "mask_all_media",
    "download_concurrency", "transcode_concurrency", "ffmpeg_threads", "job_timeout_seconds", "max_disk_mb",
    "source_download_concurrency",
    "tmp_ttl_hours", "thumb_max_px", "sticker_format",
    "backup_interval_hours", "backup_keep",
    "job_retention_days",
    "trash_retention_days",
    "security_retention_days",
    "public_base_url",
}

# key -> (minimum, maximum)；maximum=None 表示不设上限。
INT_SETTINGS: dict[str, tuple[int, int | None]] = {
    "page_size": (1, 1000),
    "max_file_size_mb": (0, None),
    "local_upload_max_files": (1, 50),
    "local_upload_max_file_mb": (0, None),
    "local_upload_max_total_mb": (0, None),
    "ingest_rate_per_min": (1, 100000),
    "download_concurrency": (1, 64),
    "source_download_concurrency": (1, 16),
    "transcode_concurrency": (1, 32),
    "ffmpeg_threads": (0, 64),
    "job_timeout_seconds": (0, 86400),
    "max_disk_mb": (0, None),
    "tmp_ttl_hours": (0, None),
    "thumb_max_px": (16, 4096),
    "backup_interval_hours": (0, None),
    "backup_keep": (1, 365),
    "job_retention_days": (0, 3650),
    "trash_retention_days": (0, 3650),
    "security_retention_days": (0, 3650),
}

INT_DEFAULTS: dict[str, int] = {
    "page_size": 50,
    "max_file_size_mb": 0,
    "local_upload_max_files": 10,
    "local_upload_max_file_mb": 200,
    "local_upload_max_total_mb": 1024,
    "ingest_rate_per_min": 30,
    "download_concurrency": 3,
    "source_download_concurrency": 2,
    "transcode_concurrency": 2,
    "ffmpeg_threads": 0,
    "job_timeout_seconds": 0,
    "max_disk_mb": 0,
    "tmp_ttl_hours": 24,
    "thumb_max_px": 512,
    "backup_interval_hours": 0,
    "backup_keep": 7,
    "job_retention_days": 30,
    "trash_retention_days": 0,
    "security_retention_days": 30,
}

_TRUE_VALUES = {"1", "true"}
_FALSE_VALUES = {"0", "false"}


def normalize_public_base_url(value: Any) -> str | None:
    """校验并规范化公开基础 URL；空值返回 ""，非法值返回 None。

    - 仅允许 http/https，且必须有主机名。
    - 去掉首尾空白与末尾斜杠，不保留查询串/片段。
    """
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return ""
    candidate = candidate.rstrip("/")
    if not candidate or any(ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.query or parsed.fragment:
        return None
    return candidate


def message_deep_link(
    message_id: Any,
    base_url: str | None = None,
    *,
    absolute: bool = False,
) -> str | None:
    """构造消息深链：配置了 base 时返回 ``{base}/m/{id}``。

    未配置 base 时默认返回相对路径 ``/m/{id}``；``absolute=True`` 时返回 None，
    用于 Bot 等无法使用相对链接的场景。
    """
    try:
        mid = int(message_id)
    except (TypeError, ValueError):
        return None
    if mid <= 0:
        return None
    path = f"/m/{mid}"
    base = normalize_public_base_url(base_url) if base_url is not None else ""
    if base:
        return f"{base}{path}"
    return None if absolute else path


build_message_deep_link = message_deep_link


def _coerce_int(value: Any, minimum: int, maximum: int | None) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    if parsed < minimum or (maximum is not None and parsed > maximum):
        return None
    return parsed


def coerce_bool(value: Any) -> bool | None:
    """把 bool/"1"/"0"/"true"/"false" 归一化为布尔；非法值返回 None。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
    return None


def _valid_timezone(value: Any) -> str | None:
    """返回可被 zoneinfo 识别的 IANA 时区名；非法/空值返回 None。"""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None
    return candidate


class SettingsService:
    def __init__(self) -> None:
        self._app = get_settings()
        self._crypto = CryptoBox(self._app.data_dir / "encryption.key")

    # --- 明文配置 ---
    def get_plain(self, key: str, default: str | None = None) -> str | None:
        with session_scope() as db:
            row = db.get(Setting, key)
            return row.value if row and row.value is not None else default

    def set_plain(self, key: str, value: str) -> None:
        with session_scope() as db:
            row = db.get(Setting, key)
            if row is None:
                db.add(Setting(key=key, value=value))
            else:
                row.value = value

    def get_bool(self, key: str, default: bool = False) -> bool:
        return (self.get_plain(key, "1" if default else "0") or "0") == "1"

    def _default_int(self, key: str) -> int:
        if key == "max_file_size_mb":
            return self._app.max_file_size_mb
        if key == "download_concurrency":
            return self._app.download_concurrency
        if key == "transcode_concurrency":
            return self._app.transcode_concurrency
        if key == "thumb_max_px":
            return self._app.thumb_max_px
        if key == "ffmpeg_threads":
            return self._app.ffmpeg_threads
        if key == "job_timeout_seconds":
            return self._app.job_timeout_seconds
        return INT_DEFAULTS.get(key, 0)

    def get_int(self, key: str, default: int | None = None, *, minimum: int | None = None, maximum: int | None = None) -> int:
        fallback = self._default_int(key) if default is None else int(default)
        if minimum is not None and fallback < minimum:
            fallback = minimum
        raw = self.get_plain(key)
        if raw in (None, ""):
            return fallback
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return fallback
        spec = INT_SETTINGS.get(key)
        if spec is not None:
            minimum = spec[0] if minimum is None else minimum
            maximum = spec[1] if maximum is None else maximum
        if minimum is not None and value < minimum:
            return fallback
        if maximum is not None and value > maximum:
            return fallback
        return value

    def get_sticker_format(self) -> str:
        raw = self.get_plain("sticker_format", self._app.sticker_format) or self._app.sticker_format
        return raw if raw in STICKER_FORMATS else "webp"

    def _coerce_plain(self, key: str, value: Any) -> str | None:
        if key == "language":
            return value if value in ("zh", "en") else None
        if key == "access_mode":
            return value if value in ACCESS_MODES else None
        if key == "sticker_format":
            return value if value in STICKER_FORMATS else None
        if key == "public_base_url":
            return normalize_public_base_url(value)
        if key in ("notify_admin_on_ingest", "allow_official_fallback", "mask_all_media"):
            flag = coerce_bool(value)
            return None if flag is None else ("1" if flag else "0")
        if key == "admin_tg_id":
            if value is None or str(value).strip() == "":
                return ""
            ids = self._parse_admin_ids(value)
            return ",".join(str(i) for i in ids) if ids else None
        if key in INT_SETTINGS:
            minimum, maximum = INT_SETTINGS[key]
            number = _coerce_int(value, minimum, maximum)
            return None if number is None else str(number)
        if key in ("timezone", "theme"):
            if not isinstance(value, str) or not value.strip():
                return None
            return value.strip()
        return None

    def export_plain(self) -> dict[str, Any]:
        """导出非机密设置（带类型），绝不包含任何 secret。"""
        values: dict[str, Any] = {
            "language": self.get_language(),
            "timezone": self.get_timezone(),
            "theme": self.get_plain("theme", "system") or "system",
            "access_mode": self.get_access_mode(),
            "admin_tg_id": ",".join(str(i) for i in self.get_admin_tg_ids()) or None,
            "notify_admin_on_ingest": self.get_notify_admin_on_ingest(),
            "allow_official_fallback": self.get_allow_official_fallback(),
            "mask_all_media": self.get_mask_all_media(),
            "sticker_format": self.get_sticker_format(),
            "public_base_url": self.get_public_base_url(),
        }
        for key, (minimum, maximum) in INT_SETTINGS.items():
            values[key] = self.get_int(
                key, self._default_int(key), minimum=minimum, maximum=maximum
            )
        return values

    def import_plain(self, data: Any) -> dict[str, list[str]]:
        """导入非机密设置：仅白名单键，类型/范围校验失败则跳过。"""
        if not isinstance(data, dict):
            raise ValueError("设置数据必须是对象")
        applied: list[str] = []
        skipped: list[str] = []
        for key, value in data.items():
            if key not in PLAIN_KEYS:
                skipped.append(key)
                continue
            stored = self._coerce_plain(key, value)
            if stored is None:
                skipped.append(key)
                continue
            self.set_plain(key, stored)
            applied.append(key)
        return {"applied": applied, "skipped": skipped}

    # --- 机密 ---
    def get_secret(self, key: str) -> str | None:
        with session_scope() as db:
            row = db.get(Secret, key)
            if row is None:
                return None
            return self._crypto.decrypt(row.ciphertext)

    def set_secret(self, key: str, value: str) -> None:
        ciphertext = self._crypto.encrypt(value)
        with session_scope() as db:
            row = db.get(Secret, key)
            if row is None:
                db.add(Secret(key=key, ciphertext=ciphertext))
            else:
                row.ciphertext = ciphertext

    def delete_secret(self, key: str) -> None:
        with session_scope() as db:
            row = db.get(Secret, key)
            if row is not None:
                db.delete(row)

    # --- 应用状态 ---
    def get_state(self, key: str, default: str | None = None) -> str | None:
        with session_scope() as db:
            row = db.get(AppState, key)
            return row.value if row and row.value is not None else default

    def set_state(self, key: str, value: str) -> None:
        with session_scope() as db:
            row = db.get(AppState, key)
            if row is None:
                db.add(AppState(key=key, value=value))
            else:
                row.value = value

    # --- 业务封装 ---
    def is_onboarded(self) -> bool:
        return self.get_state("onboarded") == "1"

    def set_onboarded(self) -> None:
        self.set_state("onboarded", "1")

    def get_admin(self) -> tuple[str | None, str | None]:
        from vaultpup.db import users

        user = users.get_primary()
        if user is not None:
            return user.username, user.password_hash
        username = self.get_secret("admin_username")
        password_hash = self.get_secret("admin_password_hash")
        if username and password_hash:
            users.ensure_admin(username, password_hash)
        return username, password_hash

    def ensure_admin_user(self) -> None:
        """把旧版 secrets 中的管理员迁移到 users 表（幂等）。"""
        if not self.is_onboarded():
            return
        from vaultpup.db import users

        if users.get_primary() is not None:
            return
        username = self.get_secret("admin_username")
        password_hash = self.get_secret("admin_password_hash")
        if username and password_hash:
            users.ensure_admin(username, password_hash)

    def set_admin(self, username: str, password_hash: str) -> None:
        from vaultpup.db import users

        users.upsert_admin(username, password_hash)
        # 保留旧 secrets 以兼容降级；users 表存在时不会再读这两个字段。
        self.set_secret("admin_username", username)
        self.set_secret("admin_password_hash", password_hash)

    @staticmethod
    def _parse_admin_ids(value: Any) -> list[int]:
        raw = str(value or "")
        out: list[int] = []
        for part in re.split(r"[\s,;]+", raw):
            part = part.strip()
            if not part:
                continue
            try:
                number = int(part)
            except (TypeError, ValueError):
                continue
            if number > 0 and number not in out:
                out.append(number)
        return out

    def get_admin_tg_ids(self) -> list[int]:
        return self._parse_admin_ids(self.get_plain("admin_tg_id"))

    def get_admin_tg_id(self) -> int | None:
        ids = self.get_admin_tg_ids()
        return ids[0] if ids else None

    def set_admin_tg_id(self, value: int | str | None) -> None:
        ids = self._parse_admin_ids(value)
        self.set_plain("admin_tg_id", ",".join(str(i) for i in ids))

    def get_language(self) -> str:
        lang = self.get_plain("language", "zh") or "zh"
        return lang if lang in ("zh", "en") else "zh"

    def get_timezone(self) -> str:
        """数据库时区优先；缺失或非法时回退到环境/config 的应用时区。"""
        configured = _valid_timezone(self.get_plain("timezone"))
        if configured:
            return configured
        fallback = _valid_timezone(self._app.tz)
        return fallback or "UTC"

    def get_notify_admin_on_ingest(self) -> bool:
        return coerce_bool(self.get_plain("notify_admin_on_ingest", "false")) is True

    def set_notify_admin_on_ingest(self, value: Any) -> None:
        parsed = coerce_bool(value)
        if parsed is None:
            raise ValueError(f"非法通知开关值: {value}")
        self.set_plain("notify_admin_on_ingest", "1" if parsed else "0")

    def get_allow_official_fallback(self) -> bool:
        return coerce_bool(self.get_plain("allow_official_fallback", "false")) is True

    def set_allow_official_fallback(self, value: Any) -> None:
        parsed = coerce_bool(value)
        if parsed is None:
            raise ValueError(f"非法官方回退开关值: {value}")
        self.set_plain("allow_official_fallback", "1" if parsed else "0")

    def get_mask_all_media(self) -> bool:
        return coerce_bool(self.get_plain("mask_all_media", "false")) is True

    def set_mask_all_media(self, value: Any) -> None:
        parsed = coerce_bool(value)
        if parsed is None:
            raise ValueError(f"非法媒体遮罩开关值: {value}")
        self.set_plain("mask_all_media", "1" if parsed else "0")

    def get_ingest_rate_per_min(self) -> int:
        raw = self.get_plain("ingest_rate_per_min", "30") or "30"
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return 30
        return value if value > 0 else 30

    def set_ingest_rate_per_min(self, value: int | str) -> None:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"非法入库限流值: {value}") from exc
        if parsed < 1:
            raise ValueError(f"非法入库限流值: {value}")
        self.set_plain("ingest_rate_per_min", str(parsed))

    def get_security_retention_days(self) -> int:
        return self.get_int("security_retention_days", INT_DEFAULTS["security_retention_days"])

    def set_security_retention_days(self, value: int | str) -> None:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"非法安全观察保留天数: {value}") from exc
        if parsed < 0:
            raise ValueError(f"非法安全观察保留天数: {value}")
        self.set_plain("security_retention_days", str(min(parsed, 3650)))

    def get_public_base_url(self) -> str | None:
        normalized = normalize_public_base_url(self.get_plain("public_base_url"))
        return normalized or None

    def set_public_base_url(self, value: Any) -> None:
        normalized = normalize_public_base_url(value)
        if normalized is None:
            raise ValueError(f"非法公开基础 URL: {value}")
        self.set_plain("public_base_url", normalized)

    def get_message_deep_link(self, message_id: Any, *, absolute: bool = False) -> str | None:
        return message_deep_link(message_id, self.get_public_base_url(), absolute=absolute)

    def get_access_mode(self) -> str:
        mode = self.get_plain("access_mode", "personal") or "personal"
        return mode if mode in ACCESS_MODES else "personal"

    def set_access_mode(self, mode: str) -> None:
        if mode not in ACCESS_MODES:
            raise ValueError(f"非法访问模式: {mode}")
        self.set_plain("access_mode", mode)

    def get_bot_credentials(self) -> dict[str, Any]:
        """数据库优先，环境变量兜底；去掉粘贴时带上的首尾空白。"""
        token = (self.get_secret("bot_token") or self._app.bot_token or "").strip()
        raw_id = (self.get_secret("api_id") or str(self._app.api_id or "")).strip()
        api_hash = (self.get_secret("api_hash") or self._app.api_hash or "").strip()
        try:
            api_id = int(raw_id) if raw_id else None
        except (TypeError, ValueError):
            api_id = None
        return {
            "bot_token": token or None,
            "api_id": api_id,
            "api_hash": api_hash or None,
        }

    def _proxy_display(self) -> str | None:
        raw = self.get_secret("proxy_url")
        if not raw:
            return None
        try:
            from vaultpup.settings.proxy import ProxyError, parse_proxy_url

            cfg = parse_proxy_url(raw)
            return f"{cfg.scheme}://{cfg.host}:{cfg.port}"
        except (ValueError, ProxyError):
            return "***"

    def masked_settings(self) -> dict[str, Any]:
        return {
            "access_mode": self.get_access_mode(),
            "admin_tg_id": self.get_admin_tg_id(),
            "admin_tg_ids": self.get_admin_tg_ids(),
            "language": self.get_language(),
            "timezone": self.get_timezone(),
            "theme": self.get_plain("theme", "system"),
            "page_size": self.get_int("page_size", 50),
            "max_file_size_mb": self.get_int("max_file_size_mb", self._app.max_file_size_mb),
            "local_upload_max_files": self.get_int("local_upload_max_files", 10),
            "local_upload_max_file_mb": self.get_int("local_upload_max_file_mb", 200),
            "local_upload_max_total_mb": self.get_int("local_upload_max_total_mb", 1024),
            "ingest_rate_per_min": self.get_ingest_rate_per_min(),
            "notify_admin_on_ingest": self.get_notify_admin_on_ingest(),
            "allow_official_fallback": self.get_allow_official_fallback(),
            "mask_all_media": self.get_mask_all_media(),
            "download_concurrency": self.get_int("download_concurrency", self._app.download_concurrency),
            "source_download_concurrency": self.get_int("source_download_concurrency", 2),
            "transcode_concurrency": self.get_int("transcode_concurrency", self._app.transcode_concurrency),
            "ffmpeg_threads": self.get_int("ffmpeg_threads", self._app.ffmpeg_threads),
            "job_timeout_seconds": self.get_int("job_timeout_seconds", self._app.job_timeout_seconds),
            "max_disk_mb": self.get_int("max_disk_mb", 0),
            "tmp_ttl_hours": self.get_int("tmp_ttl_hours", 24),
            "thumb_max_px": self.get_int("thumb_max_px", self._app.thumb_max_px),
            "sticker_format": self.get_sticker_format(),
            "public_base_url": self.get_public_base_url(),
            "backup_interval_hours": self.get_int("backup_interval_hours", 0),
            "backup_keep": self.get_int("backup_keep", 7),
            "job_retention_days": self.get_int("job_retention_days", 30),
            "trash_retention_days": self.get_int("trash_retention_days", 0),
            "security_retention_days": self.get_security_retention_days(),
            "bot_token": "***" if self.get_secret("bot_token") else None,
            "api_id": self.get_secret("api_id") or (str(self._app.api_id) if self._app.api_id else None),
            "api_hash": "***" if (self.get_secret("api_hash") or self._app.api_hash) else None,
            "proxy_url": "***" if self.get_secret("proxy_url") else None,
            "proxy_display": self._proxy_display(),
            "backup_passphrase": "***" if self.get_secret("backup_passphrase") else None,
        }


@lru_cache
def get_settings_service() -> SettingsService:
    return SettingsService()
