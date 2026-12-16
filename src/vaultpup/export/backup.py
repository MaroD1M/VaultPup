"""备份 / 恢复 / 媒体孤儿清理。

备份归档结构（.tar.gz）::

    db/vaultpup.db        SQLite 一致性快照（VACUUM INTO）
    media/...            媒体目录（blobs/thumbs/stickers 等）
    encryption.key       若存在则包含
    config/sanitized.json  脱敏后的配置（仅参考，不含机密）
    manifest.json        备份元数据

在线恢复（Web「维护模式」）不使用 :func:`restore_backup` 直接覆盖运行中的
SQLite，而是先解包到临时目录，再原子替换数据库/媒体；调用方必须先停止
ingest、worker 与 bot-api，并在成功后重启容器。
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from vaultpup import __version__
from vaultpup.config import get_settings
from vaultpup.export.backup_crypto import (
    BackupCryptoError,
    decrypt_archive,
    encrypt_archive,
    is_encrypted_archive,
)
from vaultpup.logging import get_logger

log = get_logger(__name__)

SENSITIVE_FIELDS = {"bot_token", "api_hash", "web_password", "secret_key"}
PLAIN_SUFFIX = ".tar.gz"
ENCRYPTED_SUFFIX = ".tar.gz.enc"
MAX_ARCHIVE_MEMBERS = 100_000
MIN_FREE_MARGIN_BYTES = 64 * 1024 * 1024
_BACKUP_LOCK = threading.Lock()


class BackupError(RuntimeError):
    """备份、恢复或清理失败。"""


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _sanitized_config() -> dict[str, Any]:
    data = get_settings().model_dump()
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key in SENSITIVE_FIELDS and value:
            out[key] = "***"
        elif isinstance(value, Path):
            out[key] = str(value)
        else:
            out[key] = value
    return out


def _vacuum_into(db_path: Path, snapshot: Path) -> None:
    """使用 SQLite VACUUM INTO 生成一致快照（含 WAL 中已提交数据）。"""
    if snapshot.exists():
        raise BackupError(f"快照目标已存在: {snapshot}")
    escaped = str(snapshot).replace("'", "''")
    try:
        conn = sqlite3.connect(str(db_path), timeout=30, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute(f"VACUUM INTO '{escaped}'")
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise BackupError(f"SQLite 快照失败: {exc}") from exc
    if not snapshot.is_file():
        raise BackupError("SQLite 快照未生成")


def _redact(text: str) -> str:
    """隐去文本中数据库 URL 的密码，避免写入日志或异常。"""
    return re.sub(r"(://[^:/@\s]+:)[^@\s]+@", r"\1***@", text)


def _safe_parts(name: str) -> tuple[str, ...]:
    """把 tar 成员名转换为安全的相对路径片段；拒绝绝对路径与 .. 穿越。"""
    normalized = name.replace("\\", "/")
    if not normalized or normalized in (".", "./"):
        return ()
    if normalized.startswith("/"):
        raise BackupError(f"不安全的备份成员路径（绝对路径）: {name!r}")
    if len(normalized) > 1 and normalized[1] == ":":
        raise BackupError(f"不安全的备份成员路径（盘符）: {name!r}")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise BackupError(f"不安全的备份成员路径（路径穿越）: {name!r}")
    return tuple(part for part in path.parts if part not in ("", "."))


def _list_members(archive: Path) -> list[tuple[tuple[str, ...], bool]]:
    """校验归档并返回 (相对路径片段, 是否目录) 列表。"""
    members: list[tuple[tuple[str, ...], bool]] = []
    try:
        with tarfile.open(archive, "r:gz") as tar:
            infos = tar.getmembers()
            if len(infos) > MAX_ARCHIVE_MEMBERS:
                raise BackupError(f"备份成员过多（上限 {MAX_ARCHIVE_MEMBERS}）")
            for info in infos:
                parts = _safe_parts(info.name)
                if not parts:
                    continue
                if info.issym() or info.islnk():
                    raise BackupError(f"备份包含不支持的链接成员: {info.name!r}")
                if not (info.isfile() or info.isdir()):
                    raise BackupError(f"备份包含不支持的成员类型: {info.name!r}")
                members.append((parts, info.isdir()))
    except tarfile.TarError as exc:
        raise BackupError(f"无效的备份归档: {archive}: {exc}") from exc
    if not members:
        raise BackupError(f"备份归档为空: {archive}")
    return members


def _verify_archive(archive: Path) -> list[tuple[tuple[str, ...], bool]]:
    members = _list_members(archive)
    names = {"/".join(parts) for parts, _ in members}
    if "db/vaultpup.db" not in names:
        raise BackupError("备份缺少数据库快照 db/vaultpup.db")
    if "manifest.json" not in names:
        raise BackupError("备份缺少 manifest.json")
    return members


def _ensure_free_space(directory: Path, incoming: int, label: str) -> None:
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        return
    if incoming > max(0, free - MIN_FREE_MARGIN_BYTES):
        raise BackupError(f"{label}所需空间不足（需要 {incoming} 字节，可用 {free} 字节）")


def _extract_validated(archive: Path, dest: Path) -> None:
    dest = dest.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        infos = tar.getmembers()
        if len(infos) > MAX_ARCHIVE_MEMBERS:
            raise BackupError(f"备份成员过多（上限 {MAX_ARCHIVE_MEMBERS}）")
        total_size = sum(max(0, info.size) for info in infos if info.isfile())
        _ensure_free_space(dest, total_size, "解包备份")
        for info in infos:
            parts = _safe_parts(info.name)
            if not parts:
                continue
            if info.issym() or info.islnk():
                raise BackupError(f"备份包含不支持的链接成员: {info.name!r}")
            if not (info.isfile() or info.isdir()):
                raise BackupError(f"备份包含不支持的成员类型: {info.name!r}")
            target = dest.joinpath(*parts)
            if not target.resolve().is_relative_to(dest):
                raise BackupError(f"备份成员逃逸目标目录: {info.name!r}")
            if info.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(info)
            if src is None:
                raise BackupError(f"无法读取备份成员: {info.name!r}")
            with src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            try:
                os.chmod(target, info.mode & 0o777)
            except OSError:
                pass


def _env_passphrase() -> str | None:
    value = os.environ.get("VAULTPUP_BACKUP_PASSPHRASE")
    if value is None:
        return None
    value = value.strip()
    return value or None


def _target_for(dest: Path | None, encrypted: bool) -> Path:
    settings = get_settings()
    suffix = ENCRYPTED_SUFFIX if encrypted else PLAIN_SUFFIX
    if dest is None:
        return settings.data_dir / "backups" / f"vaultpup-{_timestamp()}{suffix}"
    target = Path(dest)
    name = target.name
    if encrypted:
        if name.endswith(ENCRYPTED_SUFFIX):
            return target
        if name.endswith(PLAIN_SUFFIX):
            return target.with_name(name[: -len(PLAIN_SUFFIX)] + ENCRYPTED_SUFFIX)
        return target.with_name(f"{name}{ENCRYPTED_SUFFIX}")
    if name.endswith(ENCRYPTED_SUFFIX):
        raise BackupError("目标是加密备份，但未提供密码")
    return target


def _build_archive(
    db_path: Path,
    tmp_archive: Path,
    *,
    encrypted: bool,
) -> None:
    settings = get_settings()
    db_member = "db/vaultpup.db"
    with tempfile.TemporaryDirectory(prefix="vaultpup-backup-") as td:
        work = Path(td)
        snapshot = work / "vaultpup.db"
        _vacuum_into(db_path, snapshot)

        manifest = {
            "format": "vaultpup-backup",
            "format_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "app_version": __version__,
            "db_member": db_member,
            "encrypted": encrypted,
            "includes": [db_member, "media/", "local/", "profile/", "encryption.key?", "config/sanitized.json"],
        }
        manifest_path = work / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        sanitized_path = work / "sanitized.json"
        sanitized_path.write_text(
            json.dumps(_sanitized_config(), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

        media_dir = settings.media_dir
        local_dir = settings.data_dir / "local"
        profile_dir = settings.data_dir / "profile"
        key_path = settings.data_dir / "encryption.key"

        with tarfile.open(tmp_archive, "w:gz", dereference=True) as tar:
            tar.add(snapshot, arcname=db_member)
            if media_dir.is_dir():
                tar.add(media_dir, arcname="media")
            if local_dir.is_dir():
                tar.add(local_dir, arcname="local")
            if profile_dir.is_dir():
                tar.add(profile_dir, arcname="profile")
            if key_path.is_file():
                tar.add(key_path, arcname="encryption.key")
            tar.add(manifest_path, arcname="manifest.json")
            tar.add(sanitized_path, arcname="config/sanitized.json")


def create_backup(dest: Path | None = None, *, passphrase: str | None = None) -> Path:
    """创建备份（全局串行化，避免并发覆盖），返回产物路径。"""
    with _BACKUP_LOCK:
        return _create_backup_unlocked(dest, passphrase=passphrase)


def _create_backup_unlocked(
    dest: Path | None = None, *, passphrase: str | None = None
) -> Path:
    settings = get_settings()
    db_path = settings.resolved_db_path
    if not db_path.is_file():
        raise BackupError(f"数据库文件不存在: {db_path}")

    if passphrase is None and dest is not None and Path(dest).name.endswith(ENCRYPTED_SUFFIX):
        passphrase = _env_passphrase()
        if not passphrase:
            raise BackupError("目标是加密备份，但未提供密码（可设置 VAULTPUP_BACKUP_PASSPHRASE）")

    encrypted = bool(passphrase)
    target = _target_for(dest, encrypted)
    if target.exists() and target.is_dir():
        raise BackupError(f"备份目标是一个目录: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)

    token = uuid.uuid4().hex[:12]
    plain_tmp = target.with_name(f".{target.name}.building-{os.getpid()}-{token}.tar.gz")
    enc_tmp = target.with_name(f".{target.name}.encrypting-{os.getpid()}-{token}")
    try:
        plain_tmp.unlink(missing_ok=True)
        plain_fd = os.open(plain_tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(plain_fd)
        _build_archive(db_path, plain_tmp, encrypted=encrypted)
        _verify_archive(plain_tmp)
        if encrypted:
            assert passphrase is not None
            encrypt_archive(plain_tmp, enc_tmp, passphrase)
            os.replace(enc_tmp, target)
        else:
            os.replace(plain_tmp, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    except BackupError:
        raise
    except BackupCryptoError as exc:
        raise BackupError(f"创建加密备份失败: {_redact(str(exc))}") from exc
    except Exception as exc:  # noqa: BLE001 - 统一为清晰异常并清理半成品
        raise BackupError(f"创建备份失败: {_redact(str(exc))}") from exc
    finally:
        plain_tmp.unlink(missing_ok=True)
        enc_tmp.unlink(missing_ok=True)
    log.info("backup_created", path=str(target), encrypted=encrypted)
    return target


@contextlib.contextmanager
def _materialize_archive(
    archive: Path, passphrase: str | None
) -> Iterator[tuple[Path, bool]]:
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"备份文件不存在: {archive}")
    if not is_encrypted_archive(archive):
        yield archive, False
        return
    secret = passphrase or _env_passphrase()
    if not secret:
        raise BackupError("该备份已加密，需要密码")
    with tempfile.TemporaryDirectory(prefix="vaultpup-decrypt-") as td:
        plain = Path(td) / "archive.tar.gz"
        try:
            decrypt_archive(archive, plain, secret)
        except BackupCryptoError as exc:
            raise BackupError(str(exc)) from exc
        yield plain, True


def _inspect_plain(archive: Path) -> tuple[list[tuple[tuple[str, ...], bool]], dict[str, Any]]:
    members = _verify_archive(archive)
    manifest: dict[str, Any] = {}
    integrity = "not_checked"
    try:
        with tarfile.open(archive, "r:gz") as tar:
            try:
                m = tar.extractfile("manifest.json")
                db_member = tar.extractfile("db/vaultpup.db")
            except KeyError as exc:
                raise BackupError(f"备份缺少必要成员: {exc}") from exc
            if m is None:
                raise BackupError("备份缺少 manifest.json")
            manifest = json.loads(m.read().decode("utf-8"))
            if not isinstance(manifest, dict):
                raise BackupError("manifest.json 格式无效")
            if db_member is None:
                raise BackupError("无法读取数据库快照")
            try:
                db_size = tar.getmember("db/vaultpup.db").size
            except KeyError:
                db_size = 0
            with tempfile.TemporaryDirectory(prefix="vaultpup-verify-") as td:
                snapshot = Path(td) / "vaultpup.db"
                _ensure_free_space(Path(td), max(0, db_size), "校验数据库快照")
                with db_member, snapshot.open("wb") as out:
                    shutil.copyfileobj(db_member, out)
                conn = sqlite3.connect(str(snapshot))
                try:
                    integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
                finally:
                    conn.close()
    except (tarfile.TarError, OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"校验备份失败: {exc}") from exc
    if integrity != "ok":
        raise BackupError(f"数据库完整性检查失败: {integrity}")
    return members, {
        "members": len(members),
        "integrity": integrity,
        "format": manifest.get("format"),
        "format_version": manifest.get("format_version"),
        "app_version": manifest.get("app_version"),
        "created_at": manifest.get("created_at"),
    }


def verify_backup(archive: Path, *, passphrase: str | None = None) -> dict[str, Any]:
    """校验备份归档结构、manifest 与 SQLite 完整性；加密备份需密码。"""
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"备份文件不存在: {archive}")
    with _materialize_archive(archive, passphrase) as (plain, encrypted):
        _members, info = _inspect_plain(plain)
    return {"archive": str(archive), **info, "encrypted": encrypted}


def _copy_tree_safe(src: Path, dst: Path) -> None:
    if dst.is_symlink():
        raise BackupError(f"拒绝写入符号链接目录: {dst}")
    if dst.exists() and not dst.is_dir():
        raise BackupError(f"恢复目标不是目录: {dst}")
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            _copy_tree_safe(item, target)
        else:
            if target.is_symlink() or (target.exists() and target.is_dir()):
                raise BackupError(f"拒绝覆盖符号链接或目录: {target}")
            shutil.copy2(item, target)


def restore_backup(
    archive: Path,
    target: Path | None = None,
    *,
    force: bool = False,
    passphrase: str | None = None,
) -> Path:
    """安全解包归档到 target（默认 /data）。不删除目标中未涉及的文件。

    默认拒绝覆盖已存在的同名文件；确认覆盖时需 force=True。加密备份需密码。
    """
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"备份文件不存在: {archive}")

    settings = get_settings()
    dest = Path(target) if target is not None else settings.data_dir
    if dest.exists() and not dest.is_dir():
        raise BackupError(f"恢复目标不是目录: {dest}")

    with _materialize_archive(archive, passphrase) as (plain, _encrypted):
        _members, _info = _inspect_plain(plain)
        members = _list_members(plain)

        conflicts: list[str] = []
        for parts, is_dir in members:
            candidate = dest.joinpath(*parts)
            if is_dir:
                if candidate.exists() and not candidate.is_dir():
                    conflicts.append(str(candidate))
            elif candidate.exists():
                conflicts.append(str(candidate))
        if conflicts and not force:
            preview = "\n".join(f"  - {path}" for path in conflicts[:10])
            more = "" if len(conflicts) <= 10 else f"\n  ... 另有 {len(conflicts) - 10} 项"
            raise BackupError(
                f"目标已存在 {len(conflicts)} 个将被覆盖的文件；"
                f"如确认覆盖请加 --force：\n{preview}{more}"
            )

        if dest.is_symlink():
            raise BackupError(f"恢复目标不能是符号链接: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(
                prefix="vaultpup-restore-", dir=str(dest.parent)
            ) as td:
                stage = Path(td)
                _extract_validated(plain, stage)
                dest.mkdir(parents=True, exist_ok=True)
                for child in stage.iterdir():
                    out = dest / child.name
                    if child.is_dir():
                        _copy_tree_safe(child, out)
                    else:
                        if out.is_symlink() or (out.exists() and out.is_dir()):
                            raise BackupError(f"拒绝覆盖符号链接或目录: {out}")
                        shutil.copy2(child, out)
                db_target = (
                    settings.resolved_db_path
                    if target is None
                    else dest / "db" / "vaultpup.db"
                )
                staged_db = stage / "db" / "vaultpup.db"
                if staged_db.is_file() and db_target.resolve() != (
                    dest / "db" / "vaultpup.db"
                ).resolve():
                    if db_target.is_symlink():
                        raise BackupError(f"数据库目标不能是符号链接: {db_target}")
                    db_target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(staged_db, db_target)
                for suffix in ("-wal", "-shm"):
                    Path(str(db_target) + suffix).unlink(missing_ok=True)
        except BackupError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BackupError(f"恢复备份失败: {exc}") from exc

    log.info("backup_restored", archive=str(archive), target=str(dest))
    return dest


def _restore_aside(target: Path, stamp: str) -> Path:
    aside = target.with_name(f".{target.name}.pre-restore-{stamp}")
    counter = 1
    while aside.exists():
        aside = target.with_name(f".{target.name}.pre-restore-{stamp}-{counter}")
        counter += 1
    return aside


def _move_aside(target: Path, stamp: str, moved: list[tuple[Path, Path]]) -> None:
    if not target.exists():
        return
    aside = _restore_aside(target, stamp)
    os.replace(target, aside)
    moved.append((target, aside))


def _copy_aside(target: Path, stamp: str, moved: list[tuple[Path, Path]]) -> None:
    if not target.exists():
        return
    aside = _restore_aside(target, stamp)
    try:
        os.link(target, aside)
    except OSError:
        shutil.copy2(target, aside)
    moved.append((target, aside))


def _replace_file(src: Path, dst: Path) -> None:
    """同文件系统用 os.replace 原子替换；跨挂载点回退为临时文件+renamed。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dst)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        tmp = dst.with_name(f".{dst.name}.restore-tmp-{os.getpid()}")
        tmp.unlink(missing_ok=True)
        try:
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
        src.unlink(missing_ok=True)


def _discard(path: Path) -> None:
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("restore_cleanup_failed", path=str(path), error=str(exc))


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def hot_restore_blockers() -> list[str]:
    """返回阻止在线（热）恢复的条件；空列表表示可以尝试维护模式恢复。"""
    blockers: list[str] = []
    disabled = os.environ.get("VAULTPUP_DISABLE_HOT_RESTORE", "").strip().lower()
    if disabled in {"1", "true", "yes", "on"}:
        blockers.append("已通过 VAULTPUP_DISABLE_HOT_RESTORE 禁用在线恢复")
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_WORKERS"):
        raw = os.environ.get(name)
        if not raw:
            continue
        try:
            workers = int(raw)
        except ValueError:
            workers = 1
        if workers > 1:
            blockers.append(f"{name}={raw}：多进程模式无法保证所有进程停止写入 SQLite")
    settings = get_settings()
    for label, path in (
        ("数据目录", settings.data_dir),
        ("数据库目录", settings.resolved_db_path.parent),
    ):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            blockers.append(f"{label}不可写: {path}: {exc}")
            continue
        if not os.access(path, os.W_OK):
            blockers.append(f"{label}不可写: {path}")
    if settings.resolved_db_path.exists() and not settings.resolved_db_path.is_file():
        blockers.append(f"数据库路径不是普通文件: {settings.resolved_db_path}")
    return blockers


def _apply_restore(
    stage: Path,
    *,
    db_path: Path,
    media_dir: Path,
    local_dir: Path,
    profile_dir: Path,
    key_path: Path,
) -> tuple[bool, bool]:
    """把临时目录中的 DB/media/key 原子换入目标，失败时尽量回滚。"""
    stamp = f"{_timestamp()}-{os.getpid()}"
    moved: list[tuple[Path, Path]] = []
    created: list[Path] = []
    try:
        for suffix in ("-wal", "-shm"):
            _move_aside(Path(str(db_path) + suffix), stamp, moved)
        _copy_aside(db_path, stamp, moved)

        staged_db = stage / "db" / "vaultpup.db"
        if not staged_db.is_file():
            raise BackupError("恢复临时目录缺少数据库快照 db/vaultpup.db")
        _replace_file(staged_db, db_path)
        created.append(db_path)

        media_restored = False
        staged_media = stage / "media"
        if staged_media.is_dir():
            _move_aside(media_dir, stamp, moved)
            os.replace(staged_media, media_dir)
            created.append(media_dir)
            media_restored = True

        staged_local = stage / "local"
        if staged_local.is_dir():
            _move_aside(local_dir, stamp, moved)
            os.replace(staged_local, local_dir)
            created.append(local_dir)

        staged_profile = stage / "profile"
        if staged_profile.is_dir():
            _move_aside(profile_dir, stamp, moved)
            os.replace(staged_profile, profile_dir)
            created.append(profile_dir)

        key_restored = False
        staged_key = stage / "encryption.key"
        if staged_key.is_file():
            _copy_aside(key_path, stamp, moved)
            _replace_file(staged_key, key_path)
            created.append(key_path)
            key_restored = True
    except Exception:
        for path in reversed(created):
            _discard(path)
        for original, aside in reversed(moved):
            try:
                if aside.exists():
                    if original.exists():
                        _discard(original)
                    os.replace(aside, original)
            except OSError as exc:  # noqa: BLE001 - 回滚失败只能记录
                log.error(
                    "restore_rollback_failed",
                    target=str(original),
                    aside=str(aside),
                    error=str(exc),
                )
        raise

    for _original, aside in moved:
        _discard(aside)
    for suffix in ("-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    _fsync_dir(db_path.parent)
    _fsync_dir(media_dir.parent)
    _fsync_dir(local_dir.parent)
    _fsync_dir(profile_dir.parent)
    return media_restored, key_restored


def _disk_usage(path: Path) -> dict[str, int] | None:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return {"total": usage.total, "free": usage.free, "used": usage.used}


def _collect_conflicts(
    members: list[tuple[tuple[str, ...], bool]], dest: Path
) -> list[str]:
    conflicts: list[str] = []
    for parts, is_dir in members:
        candidate = dest.joinpath(*parts)
        if is_dir:
            if candidate.exists() and not candidate.is_dir():
                conflicts.append(str(candidate))
        elif candidate.exists():
            conflicts.append(str(candidate))
    return conflicts


def preflight_restore(
    archive: Path, *, passphrase: str | None = None
) -> dict[str, Any]:
    """恢复前预检：归档信息、加密标记、校验结果、冲突、磁盘与热恢复阻塞。"""
    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"备份文件不存在: {archive}")
    settings = get_settings()
    dest = settings.data_dir
    encrypted = is_encrypted_archive(archive)
    try:
        size = archive.stat().st_size
    except OSError:
        size = 0
    disk = _disk_usage(dest)

    info: dict[str, Any] | None = None
    verify_error: str | None = None
    conflicts: list[str] = []
    try:
        with _materialize_archive(archive, passphrase) as (plain, _encrypted):
            members, info = _inspect_plain(plain)
            conflicts = _collect_conflicts(members, dest)
    except BackupError as exc:
        verify_error = str(exc)

    blockers = hot_restore_blockers()
    return {
        "ok": True,
        "name": archive.name,
        "archive": str(archive),
        "size": size,
        "encrypted": encrypted,
        "verify": info,
        "verify_ok": info is not None,
        "verify_error": verify_error,
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "disk": disk,
        "disk_free": disk["free"] if disk else None,
        "hot_restore_blockers": blockers,
        "can_restore": info is not None and not blockers,
    }


def restore_backup_in_place(
    archive: Path,
    *,
    passphrase: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """维护模式恢复：校验->安全备份->临时解包->原子替换 DB/media/key。

    调用方必须先停止 ingest/worker/bot-api 并释放数据库连接；成功返回后需要
    重启容器（Web 进程不应继续以旧状态运行）。
    """

    def _notify(stage: str) -> None:
        if progress is None:
            return
        try:
            progress(stage)
        except Exception as exc:  # noqa: BLE001 - 进度回调不应影响恢复
            log.debug("restore_progress_callback_failed", stage=stage, error=str(exc))

    archive = Path(archive)
    if not archive.is_file():
        raise BackupError(f"备份文件不存在: {archive}")

    settings = get_settings()
    data_dir = settings.data_dir
    db_path = settings.resolved_db_path
    media_dir = settings.media_dir
    local_dir = data_dir / "local"
    profile_dir = data_dir / "profile"
    key_path = data_dir / "encryption.key"

    _notify("verify")
    with _materialize_archive(archive, passphrase) as (plain, encrypted):
        _members, info = _inspect_plain(plain)
        data_dir.mkdir(parents=True, exist_ok=True)
        safety_name = f"vaultpup-pre-restore-{_timestamp()}-{os.getpid()}.tar.gz"
        safety_path = data_dir / "backups" / safety_name
        if encrypted:
            safety = create_backup(safety_path, passphrase=passphrase or _env_passphrase())
        else:
            safety = create_backup(safety_path)
        _notify("staging")
        stage = Path(tempfile.mkdtemp(prefix=".vaultpup-restore-", dir=str(data_dir)))
        try:
            _extract_validated(plain, stage)
            _notify("restore")
            media_restored, key_restored = _apply_restore(
                stage,
                db_path=db_path,
                media_dir=media_dir,
                local_dir=local_dir,
                profile_dir=profile_dir,
                key_path=key_path,
            )
        except BackupError:
            raise
        except Exception as exc:  # noqa: BLE001 - 统一为可读异常
            raise BackupError(f"原地恢复失败: {_redact(str(exc))}") from exc
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    log.info(
        "backup_restored_in_place",
        archive=str(archive),
        db=str(db_path),
        safety_backup=str(safety),
    )
    return {
        "archive": str(archive),
        "target": str(data_dir),
        "db": str(db_path),
        "media_restored": media_restored,
        "key_restored": key_restored,
        "safety_backup": str(safety),
        "safety_backup_name": safety.name,
        "integrity": info["integrity"],
        "encrypted": encrypted,
        "requires_restart": True,
    }


def gc_media_orphans(
    *, dry_run: bool = False, min_age_seconds: float = 60.0
) -> dict[str, int]:
    """删除 media/blobs 中未被任何 media.sha256 引用的文件。"""
    from vaultpup.media.gc import GcError
    from vaultpup.media.gc import gc_media_orphans as _gc_media_orphans

    try:
        return _gc_media_orphans(dry_run=dry_run, min_age_seconds=min_age_seconds)
    except GcError as exc:
        raise BackupError(str(exc)) from exc
