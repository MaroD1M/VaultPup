"""托管 Local Bot API Server 子进程：凭据来自数据库，可热重启（改设置无需重启容器）。"""

from __future__ import annotations

import asyncio
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from vaultpup.config import get_settings
from vaultpup.logging import get_logger
from vaultpup.settings.proxy import ProxyError, proxychains_binary, wrap_botapi_command
from vaultpup.settings.service import get_settings_service

log = get_logger(__name__)
BIN = "telegram-bot-api"
_LOG_MAX_BYTES = 5 * 1024 * 1024
_ERROR_TAIL_BYTES = 8192

MODE_LOCAL = "local"
MODE_OFFICIAL_FALLBACK = "official_fallback"
MODE_STOPPED = "stopped"
OFFICIAL_API_BASE = "https://api.telegram.org"
OFFICIAL_DOWNLOAD_LIMIT_MB = 20
OFFICIAL_DOWNLOAD_LIMIT_NOTE = "官方 Bot API 单文件下载上限约 20MB；超出上限的文件将无法归档。"


def get_manager() -> "BotApiManager":
    global _manager
    if _manager is None:
        _manager = BotApiManager()
    return _manager


_manager: "BotApiManager | None" = None


class BotApiManager:
    def __init__(self) -> None:
        self._app = get_settings()
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._watch_task: asyncio.Task | None = None
        self._last_error: str | None = None
        self._log_offset: int = 0
        self._log_task: asyncio.Task | None = None
        self._stopping = False
        self._retry_delay = 5.0
        self._fallback = False
        self._recovery_task: asyncio.Task | None = None
        self._recovery_delay = 30.0

    @property
    def binary(self) -> str | None:
        return shutil.which(BIN)

    @property
    def log_path(self) -> Path:
        return self._app.data_dir / "logs" / "bot-api.log"

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def is_official_fallback(self) -> bool:
        return self._fallback

    def mode(self) -> str:
        if self.is_running():
            return MODE_LOCAL
        if self._fallback:
            return MODE_OFFICIAL_FALLBACK
        return MODE_STOPPED

    def active_api_base(self) -> str:
        return OFFICIAL_API_BASE if self._fallback else self._app.bot_api_base

    def _fallback_config(self) -> tuple[bool, bool]:
        svc = get_settings_service()
        allowed = svc.get_allow_official_fallback()
        has_token = bool(svc.get_bot_credentials().get("bot_token"))
        return allowed, has_token

    def fallback_available(self) -> bool:
        allowed, has_token = self._fallback_config()
        return allowed and has_token

    def _set_error(self, message: str) -> None:
        self._last_error = message

    def _ensure_recovery_task(self) -> None:
        if self._recovery_task is not None and not self._recovery_task.done():
            return
        self._recovery_task = asyncio.create_task(self._recover_local_loop())

    async def _recover_local_loop(self) -> None:
        try:
            while not self._stopping and self._fallback:
                await asyncio.sleep(self._recovery_delay)
                if self._stopping or not self._fallback:
                    return
                if self.is_running():
                    return
                log.info("bot_api_fallback_recovery_attempt")
                try:
                    await self.start()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - 恢复失败继续等待下一轮
                    log.warning("bot_api_fallback_recovery_failed", error=str(exc))
        finally:
            if self._recovery_task is asyncio.current_task():
                self._recovery_task = None

    def _activate_fallback(self) -> bool:
        if self._fallback:
            self._ensure_recovery_task()
            return True
        allowed, has_token = self._fallback_config()
        if not allowed:
            return False
        if not has_token:
            log.warning("bot_api_official_fallback_unavailable", reason="missing bot token")
            return False
        self._fallback = True
        self._ensure_recovery_task()
        log.warning("bot_api_official_fallback_activated", api_base=OFFICIAL_API_BASE)
        return True

    async def _notify_mode_change(self) -> None:
        try:
            from vaultpup.ingest import bot_ingest

            await bot_ingest.on_botapi_mode_changed()
        except Exception as exc:  # noqa: BLE001 - 通知失败不影响 Local 恢复
            log.warning("bot_api_mode_notify_failed", error=str(exc))

    async def _after_local_failure(self, message: str) -> None:
        """Local 启动失败/退出后尝试回退官方 Bot API，并保留清晰错误。"""
        if self._stopping:
            return
        was_fallback = self._fallback
        if self._activate_fallback():
            if not was_fallback:
                await self._notify_mode_change()
            return
        allowed, has_token = self._fallback_config()
        if allowed and not has_token:
            hint = "无法回退官方 Bot API：缺少 Bot Token。"
            if hint not in (self._last_error or ""):
                self._set_error(f"{message}\n{hint}")

    def _prepare_log(self) -> None:
        path = self.log_path
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.exists() and path.stat().st_size > _LOG_MAX_BYTES:
                backup = path.with_name(path.name + ".1")
                backup.unlink(missing_ok=True)
                path.replace(backup)
        except OSError:
            pass
        handle = path.open("ab", buffering=0)
        try:
            path.chmod(0o600)
            handle.write(
                f"\n=== {datetime.now(timezone.utc).isoformat()} bot-api start ===\n".encode()
            )
            self._log_offset = handle.tell()
        finally:
            handle.close()

    async def _pump_log(self, proc: asyncio.subprocess.Process) -> None:
        stream = proc.stdout
        if stream is None:
            return
        path = self.log_path
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("ab", buffering=0)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        try:
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    break
                try:
                    if path.exists() and path.stat().st_size + len(chunk) > _LOG_MAX_BYTES:
                        handle.close()
                        backup = path.with_name(path.name + ".1")
                        backup.unlink(missing_ok=True)
                        path.replace(backup)
                        handle = path.open("ab", buffering=0)
                        try:
                            path.chmod(0o600)
                        except OSError:
                            pass
                        self._log_offset = 0
                except OSError:
                    pass
                handle.write(chunk)
        finally:
            try:
                handle.close()
            except OSError:
                pass

    def _redact(self, text: str) -> str:
        creds = get_settings_service().get_bot_credentials()
        for value in (creds.get("api_hash"), creds.get("bot_token")):
            if value:
                text = text.replace(str(value), "***")
        return re.sub(r"(api[_-]?hash\s*[=:]\s*)\S+", r"\1***", text, flags=re.I)

    def last_error(self) -> str | None:
        """返回 bot-api 最近的错误文本（已裁剪/脱敏），供设置页展示。"""
        if self._last_error:
            return self._redact(self._last_error)
        path = self.log_path
        try:
            with path.open("rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                if 0 < self._log_offset <= size:
                    start = max(0, size - _ERROR_TAIL_BYTES)
                    fh.seek(max(self._log_offset, start))
                else:
                    fh.seek(max(0, size - _ERROR_TAIL_BYTES))
                raw = fh.read()
        except OSError:
            return None
        text = raw.decode("utf-8", errors="replace")
        text = self._redact(text).strip()
        if not text:
            return None
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        tail = "\n".join(lines[-6:])
        return tail[-1200:]

    def _friendly_error(self, text: str | None) -> str | None:
        if not text:
            return None
        lower = text.lower()
        if "address already in use" in lower or "bind failed" in lower:
            return "端口 8081 被占用；请重启容器或停止占用该端口的进程。"
        if "api_id" in lower or "api_hash" in lower or "api-hash" in lower:
            return "Telegram API ID/Hash 无效；请到 my.telegram.org 重新确认并保存。"
        if "can't create files" in lower or "can't create directories" in lower:
            return "数据目录不可写；检查 /data/bot-api 的权限。"
        if "unrecognized" in lower or "usage:" in lower:
            return "telegram-bot-api 与当前启动参数不兼容（版本差异）；请升级/重建镜像。"
        if "connection" in lower or "timed out" in lower or "timeout" in lower:
            return "bot-api 无法连接 Telegram；检查容器外网、代理和 DNS。"
        return None

    def _retryable(self, error: str | None) -> bool:
        if not error:
            return True
        lower = error.lower()
        permanent = (
            "api_id 不是",
            "api_id 必须",
            "api_hash 格式",
            "api_id/api_hash",
            "invalid api",
            "wrong api",
            "缺少 api",
            "无效",
            "代理配置无效",
            "缺少 telegram-bot-api",
        )
        return not any(item in lower for item in permanent)

    async def _watch(self, proc: asyncio.subprocess.Process) -> None:
        try:
            code = await proc.wait()
        except asyncio.CancelledError:
            return
        if self._log_task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._log_task), timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
        if self._proc is not proc or self._stopping:
            return
        self._proc = None
        self._watch_task = None
        error = self.last_error()
        hint = self._friendly_error(error)
        if hint:
            self._set_error(f"{hint}\n{error}" if error else hint)
        else:
            self._set_error(error or f"bot-api 已退出（code={code}）")
        log.error(
            "bot_api_exited",
            returncode=code,
            error=self._last_error,
            log=str(self.log_path),
        )
        await self._after_local_failure(self._last_error or "")
        if self._stopping or self._fallback:
            return
        if not self._retryable(error):
            return
        delay = self._retry_delay
        self._retry_delay = min(self._retry_delay * 2, 60.0)
        log.warning("bot_api_restart_scheduled", delay_seconds=delay)
        await asyncio.sleep(delay)
        if self._stopping or self._proc is not None:
            return
        log.info("bot_api_restarting")
        await self.start()

    async def start(self) -> bool:
        async with self._lock:
            if self.is_running():
                return True
            self._stopping = False
            self._last_error = None
            creds = get_settings_service().get_bot_credentials()
            api_id = creds.get("api_id")
            api_hash = str(creds.get("api_hash") or "").strip()
            if not (api_id and api_hash):
                message = "缺少 api_id 或 api_hash，bot-api 未启动。"
                self._set_error(message)
                log.warning("bot_api_skip_no_credentials", error=message)
                await self._after_local_failure(message)
                return False
            try:
                api_id_int = int(api_id)
            except (TypeError, ValueError):
                message = f"api_id 不是有效数字：{api_id!r}"
                self._set_error(message)
                log.error("bot_api_invalid_api_id")
                await self._after_local_failure(message)
                return False
            if api_id_int <= 0:
                message = "api_id 必须为正整数。"
                self._set_error(message)
                await self._after_local_failure(message)
                return False
            if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
                message = "api_hash 格式不正确：应为 32 位十六进制；请到 my.telegram.org 重新复制。"
                self._set_error(message)
                log.error("bot_api_invalid_api_hash_format")
                await self._after_local_failure(message)
                return False

            binary = self.binary
            if binary is None:
                message = "镜像中缺少 telegram-bot-api 可执行文件。"
                self._set_error(message)
                log.warning("bot_api_binary_missing", hint=message)
                await self._after_local_failure(message)
                return False

            workdir = self._app.data_dir / "bot-api"
            workdir.mkdir(parents=True, exist_ok=True)
            base = urlsplit(self._app.bot_api_base)
            try:
                port = base.port or 8081
            except ValueError:
                port = 8081
            (workdir / "tmp").mkdir(parents=True, exist_ok=True)
            proxy_url = get_settings_service().get_secret("proxy_url")
            proxy_conf = workdir / "proxychains.conf"
            botapi_args = [
                f"--api-id={api_id_int}",
                f"--api-hash={api_hash}",
                "--local",
                "--http-ip-address=127.0.0.1",
                f"--http-port={port}",
                f"--dir={workdir}",
                f"--temp-dir={workdir / 'tmp'}",
            ]
            try:
                cmd = wrap_botapi_command(binary, botapi_args, proxy_url, proxy_conf)
            except ProxyError as exc:
                message = f"代理配置无效：{exc}"
                self._set_error(message)
                log.error("bot_api_proxy_invalid", error=str(exc))
                await self._after_local_failure(message)
                return False
            if not proxy_url:
                proxy_conf.unlink(missing_ok=True)

            try:
                self._prepare_log()
                try:
                    self._proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                    )
                except Exception:
                    raise
            except Exception as exc:  # noqa: BLE001 - 启动失败要保留可读原因
                message = f"bot-api 启动失败：{exc}"
                self._set_error(message)
                log.error("bot_api_spawn_failed", error=str(exc))
                await self._after_local_failure(message)
                return False

            self._log_task = asyncio.create_task(self._pump_log(self._proc))
            self._watch_task = asyncio.create_task(self._watch(self._proc))
            was_fallback = self._fallback
            if was_fallback:
                self._fallback = False
                log.info("bot_api_official_fallback_cleared", api_base=self._app.bot_api_base)
            log.info(
                "bot_api_started",
                pid=self._proc.pid,
                proxy=bool(proxy_url),
                proxychains=proxychains_binary() is not None if proxy_url else None,
                log=str(self.log_path),
            )
            if was_fallback:
                await self._notify_mode_change()
            return True

    async def stop(self) -> None:
        async with self._lock:
            self._stopping = True
            self._fallback = False
            proc = self._proc
            self._proc = None
            watch = self._watch_task
            self._watch_task = None
            log_task = self._log_task
            self._log_task = None
            recovery = self._recovery_task
            self._recovery_task = None
            if watch is not None and not watch.done():
                watch.cancel()
            if recovery is not None and recovery is not asyncio.current_task() and not recovery.done():
                recovery.cancel()
            if proc is not None and proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except asyncio.TimeoutError:  # pragma: no cover
                    proc.kill()
            if log_task is not None and not log_task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(log_task), timeout=2.0)
                except Exception:  # noqa: BLE001
                    log_task.cancel()
            if recovery is not None and recovery is not asyncio.current_task():
                try:
                    await recovery
                except asyncio.CancelledError:
                    pass

    async def restart(self) -> bool:
        await self.stop()
        self._retry_delay = 5.0
        return await self.start()
