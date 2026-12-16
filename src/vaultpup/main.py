"""命令行入口：vaultpup <subcommand>。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from vaultpup import __version__
from vaultpup.config import get_settings
from vaultpup.logging import configure_logging, get_logger

log = get_logger(__name__)

SENSITIVE = {"bot_token", "api_hash", "web_password", "secret_key"}


def _cmd_db(args: argparse.Namespace) -> int:
    if args.action == "upgrade":
        from vaultpup.db.migrate import upgrade

        upgrade()
        print("database upgraded")
        return 0

    if args.action == "export":
        from vaultpup.export.exporter import (
            export_html,
            export_json,
            export_package,
            export_stickers,
        )

        json_path = getattr(args, "json_path", "") or ""
        html_path = getattr(args, "html_path", "") or ""
        package_path = getattr(args, "package_path", "") or ""
        stickers_path = getattr(args, "stickers_path", "") or ""
        if (
            not json_path
            and not html_path
            and not package_path
            and not stickers_path
            and bool(getattr(args, "path", ""))
        ):
            json_path = args.path
        if not json_path and not html_path and not package_path and not stickers_path:
            print(
                "用法: vaultpup db export --json PATH | --html PATH | --package PATH "
                "| --stickers PATH [--gif]",
                file=sys.stderr,
            )
            return 2
        scope = getattr(args, "scope", "all") or "all"
        try:
            if json_path:
                out = export_json(Path(json_path), scope=scope)
                print(f"exported json: {out}")
            if html_path:
                out = export_html(Path(html_path), scope=scope)
                print(f"exported html: {out}")
            if package_path:
                out = export_package(Path(package_path), scope=scope)
                print(f"exported package: {out}")
            if stickers_path:
                out = export_stickers(Path(stickers_path), gif=bool(getattr(args, "gif", False)))
                print(f"exported stickers: {out}")
        except Exception as exc:  # noqa: BLE001 - CLI 输出清晰错误
            print(f"db export 失败: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.action == "check":
        from sqlalchemy import text

        from vaultpup.db.session import get_engine

        try:
            with get_engine().connect() as conn:
                integrity = conn.execute(text("PRAGMA integrity_check")).scalar()
                foreign = list(conn.execute(text("PRAGMA foreign_key_check")))
        except Exception as exc:  # noqa: BLE001
            print(f"db check 失败: {exc}", file=sys.stderr)
            return 2
        print(f"integrity_check: {integrity}")
        print(f"foreign_key_check: {len(foreign)} issue(s)")
        for row in foreign[:20]:
            print(f"  {row}", file=sys.stderr)
        return 0 if integrity == "ok" and not foreign else 1

    if args.action == "import":
        from vaultpup.export.importer import ImportError, import_json, import_package

        json_path = getattr(args, "json_path", "") or ""
        package_path = getattr(args, "package_path", "") or ""
        if json_path and package_path:
            print("db import 失败: --json 与 --package 只能指定一个", file=sys.stderr)
            return 2
        if not json_path and not package_path:
            print("db import: 尚未指定导入计划，请使用 --json PATH 或 --package PATH")
            return 2
        try:
            if json_path:
                stats = import_json(Path(json_path))
                label = "json"
            else:
                stats = import_package(Path(package_path))
                label = "package"
        except ImportError as exc:
            print(f"db import 失败: {exc}", file=sys.stderr)
            return 2
        print(
            f"imported {label}: "
            f"messages_imported={stats['messages_imported']} "
            f"messages_skipped={stats['messages_skipped']} "
            f"media_imported={stats['media_imported']} "
            f"media_skipped={stats['media_skipped']} "
            f"errors={len(stats['errors'])}"
        )
        for error in stats["errors"]:
            print(f"  error: {error}", file=sys.stderr)
        return 1 if stats["errors"] else 0
    return 1


def _cmd_backup(args: argparse.Namespace) -> int:
    from vaultpup.export.backup import BackupError, create_backup, restore_backup, verify_backup

    if args.action == "verify":
        if not args.path:
            print("用法: vaultpup backup verify PATH", file=sys.stderr)
            return 2
        try:
            result = verify_backup(Path(args.path))
        except BackupError as exc:
            print(f"backup verify 失败: {exc}", file=sys.stderr)
            return 2
        print(
            f"verified: {result['archive']} members={result['members']} "
            f"integrity={result['integrity']} version={result.get('app_version')}"
        )
        return 0

    if args.action == "create":
        dest = Path(args.path) if args.path else None
        try:
            target = create_backup(dest)
        except BackupError as exc:
            print(f"backup create 失败: {exc}", file=sys.stderr)
            return 2
        print(f"created: {target}")
        return 0

    if args.action == "restore":
        if not args.path:
            print("用法: vaultpup backup restore PATH [--target DIR] [--force]", file=sys.stderr)
            return 2
        restore_target: Path | None = (
            Path(args.target) if getattr(args, "target", "") else None
        )
        try:
            out = restore_backup(Path(args.path), target=restore_target, force=args.force)
        except BackupError as exc:
            print(f"backup restore 失败: {exc}", file=sys.stderr)
            return 2
        print(f"restored: {out}")
        print("提示: 若应用正在运行，请重启以重新加载数据库。")
        return 0
    return 1


def _cmd_config(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.action == "check":
        problems = []
        if not settings.bot_token:
            problems.append("VAULTPUP_BOT_TOKEN 未设置")
        if problems:
            print("配置问题:\n  - " + "\n  - ".join(problems))
            return 2
        print("配置校验通过")
        return 0
    if args.action == "show":
        data = settings.model_dump()
        data["data_dir"] = str(settings.data_dir)
        data["db_path"] = str(settings.resolved_db_path)
        for key in SENSITIVE:
            if data.get(key):
                data[key] = "***"
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str))
        return 0
    return 1


def _cmd_media(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.action == "gc":
        if not args.tmp and not args.orphans:
            print("media gc: 指定 --tmp 或 --orphans")
            return 0

        if args.tmp:
            tmp = settings.media_dir / "tmp"
            if tmp.exists():
                for p in tmp.glob("*"):
                    try:
                        if p.is_dir():
                            shutil.rmtree(p, ignore_errors=True)
                        else:
                            p.unlink(missing_ok=True)
                    except OSError:
                        pass
            print("media gc: tmp cleaned")

        if args.orphans:
            from vaultpup.export.backup import BackupError, gc_media_orphans

            try:
                stats = gc_media_orphans(dry_run=args.dry_run)
            except BackupError as exc:
                print(f"media gc 失败: {exc}", file=sys.stderr)
                return 2
            mode = "dry-run" if args.dry_run else "applied"
            print(
                f"media gc orphans ({mode}): "
                f"total={stats['total']} referenced={stats['referenced']} "
                f"orphan={stats['orphan']} deleted={stats['deleted']} "
                f"freed_bytes={stats['freed_bytes']}"
            )
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vaultpup", description="VaultPup CLI")
    p.add_argument("--version", action="version", version=f"vaultpup {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    db = sub.add_parser("db", help="数据库")
    db.add_argument("action", choices=["upgrade", "check", "export", "import"])
    db.add_argument("path", nargs="?", default="")
    db.add_argument(
        "--json",
        dest="json_path",
        default="",
        help="导出 JSON 到指定路径 / 从指定 JSON 导入",
    )
    db.add_argument("--html", dest="html_path", default="", help="导出 HTML 到指定路径")
    db.add_argument(
        "--package",
        dest="package_path",
        default="",
        help="打包导出 ZIP 到指定路径 / 从指定 ZIP 导入",
    )
    db.add_argument(
        "--stickers", dest="stickers_path", default="", help="批量导出贴纸 ZIP 到指定路径"
    )
    db.add_argument(
        "--gif", action="store_true", help="导出贴纸时尽力转 GIF（失败回退原文件）"
    )
    db.add_argument("--scope", default="all", help="导出范围（当前仅 all）")
    db.set_defaults(func=_cmd_db)

    backup = sub.add_parser("backup", help="备份/恢复")
    backup.add_argument("action", choices=["create", "verify", "restore"])
    backup.add_argument("path", nargs="?", default="")
    backup.add_argument("--target", default="", help="恢复目标目录（默认 data_dir）")
    backup.add_argument("--force", action="store_true", help="恢复时覆盖同名文件")
    backup.set_defaults(func=_cmd_backup)

    cfg = sub.add_parser("config", help="配置")
    cfg.add_argument("action", choices=["check", "show"])
    cfg.set_defaults(func=_cmd_config)

    media = sub.add_parser("media", help="媒体维护")
    media.add_argument("action", choices=["gc"])
    media.add_argument("--tmp", action="store_true")
    media.add_argument("--orphans", action="store_true")
    media.add_argument("--dry-run", action="store_true")
    media.set_defaults(func=_cmd_media)

    return p


def cli(argv: list[str] | None = None) -> int:
    configure_logging(get_settings().log_level, json=False)
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(cli())
