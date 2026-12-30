#!/usr/bin/env python3
"""Pixel and accessibility-tree visual regression for VaultPup.

Use deterministic synthetic data, fixed dates, Playwright Chromium screenshots
and ARIA snapshots. Baselines live in e2e/visual-baseline/.

Usage:
    PYTHONPATH=src:e2e python e2e/visual_regression.py
    PYTHONPATH=src:e2e python e2e/visual_regression.py --update
    PYTHONPATH=src:e2e python e2e/visual_regression.py --artifacts /tmp/vaultpup-visual
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(E2E_DIR))
sys.path.insert(0, str(REPO_ROOT / "src"))

from smoke import _free_port, _prepare_frontend, _start_server, _stop_server  # noqa: E402

ADMIN_USER = "admin"
ADMIN_PASSWORD = "visual-password-123"
CHAT_ID = -1007777777777
OTHER_CHAT_ID = -1008888888888
BASE_TIME = datetime(2024, 3, 1, 10, 0, tzinfo=timezone.utc)
BASELINE_DIR = REPO_ROOT / "e2e" / "visual-baseline"


def _log(message: str) -> None:
    print(f"    {message}", flush=True)


def _step(message: str) -> None:
    print(f"\n==> {message}", flush=True)


def _gradient(path: Path, size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]) -> None:
    width, height = size
    image = Image.new("RGB", size)
    pixels = image.load()
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(
            int(top[index] * (1 - ratio) + bottom[index] * ratio)
            for index in range(3)
        )
        for x in range(width):
            pixels[x, y] = color
    draw = ImageDraw.Draw(image)
    radius = min(width, height) // 5
    draw.ellipse(
        (width // 5, height // 3, width // 5 + radius * 2, height // 3 + radius * 2),
        outline=(255, 255, 255),
        width=max(2, width // 160),
    )
    image.save(path, "JPEG", quality=88)


def _seed(data_dir: Path) -> int:
    os.environ["VAULTPUP_DATA_DIR"] = str(data_dir)
    os.environ["VAULTPUP_DB_PATH"] = str(data_dir / "db" / "vaultpup.db")
    os.environ["VAULTPUP_FRONTEND_DIST"] = str(REPO_ROOT / "frontend" / "dist")

    from sqlalchemy import select

    from vaultpup.access import security as security_mod
    from vaultpup.access.pending import add_rule, audit
    from vaultpup.db import org_repo, repository, search
    from vaultpup.db.migrate import upgrade
    from vaultpup.db.models import (
        AuditLog,
        CollectionLink,
        Job,
        LocalThread,
        LocalThreadAttachment,
        LocalThreadMessage,
        Media,
        Message,
        SecurityEvent,
    )
    from vaultpup.db.session import get_engine, session_scope
    from vaultpup.dto import MediaRef, MessageData
    from vaultpup.settings.service import get_settings_service
    from vaultpup.sync import queue
    from vaultpup.web.auth import hash_password

    _step("初始化固定视觉数据")
    upgrade()
    service = get_settings_service()
    service.set_admin(ADMIN_USER, hash_password(ADMIN_PASSWORD))
    service.set_plain("language", "en")
    service.set_plain("timezone", "UTC")
    service.set_access_mode("open")
    service.set_plain("security_retention_days", "0")
    service.set_onboarded()

    account = repository.ensure_account("bot", 0, display_name="Visual Bot")
    blobs = data_dir / "media" / "blobs"
    thumbs = data_dir / "media" / "thumbs"
    blobs.mkdir(parents=True, exist_ok=True)
    thumbs.mkdir(parents=True, exist_ok=True)
    photo = blobs / "visual-photo.jpg"
    photo_thumb = thumbs / "visual-photo.webp"
    _gradient(photo, (900, 600), (28, 69, 92), (78, 156, 150))
    Image.open(photo).resize((420, 280)).save(photo_thumb, "WEBP", quality=88)

    def add(
        tg_id: int,
        *,
        chat_id: int = CHAT_ID,
        chat_title: str = "Visual Lab",
        username: str = "visual_lab",
        text: str | None = None,
        caption: str | None = None,
        content_type: str = "text",
        sender: str = "Avery",
        forward_kind: str = "none",
        forward_name: str | None = None,
        media: list[MediaRef] | None = None,
        minutes: int = 0,
    ) -> int:
        return repository.upsert_message(
            MessageData(
                account_id=account,
                source="forward",
                tg_chat_id=chat_id,
                tg_message_id=tg_id,
                content_type=content_type,  # type: ignore[arg-type]
                text=text,
                caption=caption,
                sender_name=sender,
                forward_kind=forward_kind,  # type: ignore[arg-type]
                forward_name=forward_name,
                date=BASE_TIME + timedelta(minutes=minutes),
                chat_type="channel",
                chat_title=chat_title,
                chat_username=username,
                message_link=f"https://t.me/vaultpup_visual/{tg_id}",
                media=media or [],
            )
        )

    first = add(
        1,
        content_type="photo",
        caption="A deterministic visual baseline message.",
        media=[
            MediaRef(
                kind="photo",
                file_id="visual-photo",
                file_unique_id="visual-photo-unique",
                mime="image/jpeg",
                width=900,
                height=600,
            )
        ],
    )
    add(2, text="Searchable baseline note with a stable message body.", sender="Mina", minutes=1)
    add(
        3,
        content_type="document",
        caption="Release checklist and archive notes.",
        sender="Noah",
        forward_kind="channel",
        forward_name="Archive Guild",
        minutes=2,
    )
    add(4, text="A compact second line for layout regression.", sender="Avery", minutes=3)
    add(
        5,
        chat_id=OTHER_CHAT_ID,
        chat_title="Personal Log",
        username="personal_log",
        text="Stable secondary source.",
        sender="Mina",
        minutes=-60,
    )
    add(
        6,
        chat_id=OTHER_CHAT_ID,
        chat_title="Personal Log",
        username="personal_log",
        text="Another fixed line.",
        sender="Noah",
        minutes=-59,
    )

    with session_scope() as db:
        for media in db.scalars(select(Media).where(Media.message_id == first)):
            media.status = "ready"
            media.blob_path = str(photo)
            media.thumb_path = str(photo_thumb)
            media.sha256 = "visual-photo"

    org_repo.toggle_favorite(first)
    tag = org_repo.create_tag("Design")
    org_repo.set_message_tags(first, [tag["name"]])
    folder = org_repo.create_folder("Archive")
    org_repo.add_messages_to_folder(folder["id"], [first])
    add_rule("chat", CHAT_ID, "allow", title="Visual Lab", actor=ADMIN_USER)
    add_rule("user", 123456789, "allow", username="visual_user", title="Visual User", actor=ADMIN_USER)
    audit("settings.update", actor=ADMIN_USER, target="settings", detail='{"applied": ["language"]}')
    security_mod.record_observation(
        "user",
        998877,
        username="unknown_pup",
        display_name="Unknown Pup",
        event_type="command",
        command_name="find",
        text_length=24,
    )
    security_mod.record_observation(
        "channel",
        -1009999999999,
        tg_chat_id=-1009999999999,
        username="leak_feed",
        display_name="Leak Feed",
        event_type="media",
        content_type="video",
        media_count=4,
        size_bytes=48 * 1024 * 1024,
    )
    with session_scope() as db:
        for index, row in enumerate(db.scalars(select(SecurityEvent))):
            row.first_seen = BASE_TIME + timedelta(minutes=20 + index)
            row.last_seen = BASE_TIME + timedelta(minutes=24 + index)

    trash_id = add(9, text="Trashed visual sample.", sender="Noah", minutes=10)
    repository.soft_delete_message(trash_id)
    with session_scope() as db:
        row = db.get(Message, trash_id)
        if row is not None:
            row.deleted_at = BASE_TIME + timedelta(minutes=31)
        for audit_row in db.scalars(select(AuditLog)):
            audit_row.created_at = BASE_TIME
        for job in db.scalars(select(Job)):
            job.created_at = BASE_TIME
            job.updated_at = BASE_TIME

    job_ids = [
        queue.enqueue("download", {"media_id": 7001}, dedup_key="visual-job-1"),
        queue.enqueue("transcode", {"media_id": 7002}, dedup_key="visual-job-2"),
        queue.enqueue("sync", {"chat_id": CHAT_ID}, dedup_key="visual-job-3"),
    ]
    with session_scope() as db:
        rows = list(db.scalars(select(Job).where(Job.id.in_(job_ids))))
        rows[0].status = "done"
        rows[0].attempts = 1
        rows[0].created_at = BASE_TIME - timedelta(seconds=18)
        rows[0].updated_at = BASE_TIME
        rows[0].started_at = BASE_TIME - timedelta(seconds=18)
        rows[1].status = "failed"
        rows[1].attempts = 5
        rows[1].last_error = "Telegram timeout"
        rows[1].created_at = BASE_TIME - timedelta(seconds=42)
        rows[1].updated_at = BASE_TIME
        rows[1].started_at = BASE_TIME - timedelta(seconds=42)
        rows[2].status = "pending"
        rows[2].attempts = 0
        rows[2].created_at = BASE_TIME
        rows[2].updated_at = BASE_TIME
        rows[2].next_run_at = datetime(2030, 1, 1, tzinfo=timezone.utc)

    local_dir = data_dir / "local" / "threads" / "1"
    local_dir.mkdir(parents=True, exist_ok=True)
    local_file = local_dir / "note.txt"
    local_file.write_bytes(b"local visual note")
    with session_scope() as db:
        thread = LocalThread(
            title="Local notes",
            created_at=BASE_TIME,
            updated_at=BASE_TIME,
        )
        db.add(thread)
        db.flush()
        db.add(
            CollectionLink(
                token="visual-collection-link-token-2026",
                thread_id=thread.id,
                title="Content collection",
                hint="Submit text, images, or files for the local archive.",
                enabled=True,
                allow_nickname=True,
                max_submissions=200,
                max_total_mb=1024,
                submission_count=0,
                submitted_bytes=0,
                created_at=BASE_TIME,
            )
        )
        db.add(
            LocalThreadMessage(
                thread_id=thread.id,
                author=ADMIN_USER,
                text="A deterministic local conversation message.",
                created_at=BASE_TIME,
                updated_at=BASE_TIME,
            )
        )
        db.add(
            LocalThreadMessage(
                thread_id=thread.id,
                author=ADMIN_USER,
                text="Local reply with attachment.",
                created_at=BASE_TIME + timedelta(minutes=1),
                updated_at=BASE_TIME + timedelta(minutes=1),
                attachments=[
                    LocalThreadAttachment(
                        file_name="note.txt",
                        mime="text/plain",
                        size_bytes=len(b"local visual note"),
                        storage_path=str(local_file),
                    )
                ],
            )
        )

    search.ensure_index(get_engine())
    get_engine().dispose()
    _log(f"admin={ADMIN_USER} chat={CHAT_ID} message={first}")
    return first


CASES = [
    ("desktop-dark-overview", 1440, 900, "dark", "/", None),
    ("desktop-dark-messages", 1440, 900, "dark", "/messages", None),
    ("desktop-dark-chat", 1440, 900, "dark", f"/chat/{CHAT_ID}", None),
    ("desktop-dark-search", 1440, 900, "dark", "/search", "search"),
    ("desktop-dark-library", 1440, 900, "dark", "/library", None),
    ("desktop-dark-access", 1440, 900, "dark", "/access", None),
    ("desktop-dark-access-security", 1440, 900, "dark", "/access?tab=security", None),
    ("desktop-dark-jobs", 1440, 900, "dark", "/jobs", None),
    ("desktop-dark-trash", 1440, 900, "dark", "/trash", None),
    ("desktop-dark-settings", 1440, 900, "dark", "/settings", None),
    ("desktop-dark-detail", 1440, 900, "dark", "detail", None),
    ("desktop-dark-local", 1440, 900, "dark", "/local", None),
    ("desktop-dark-library-shares", 1440, 900, "dark", "/library", "shares"),
    ("desktop-dark-collect", 1440, 900, "dark", "/c/visual-collection-link-token-2026", None),
    ("desktop-light-overview", 1440, 900, "light", "/", None),
    ("desktop-light-messages", 1440, 900, "light", "/messages", None),
    ("desktop-light-chat", 1440, 900, "light", f"/chat/{CHAT_ID}", None),
    ("desktop-light-search", 1440, 900, "light", "/search", "search"),
    ("desktop-light-settings", 1440, 900, "light", "/settings", None),
    ("desktop-light-local", 1440, 900, "light", "/local", None),
    ("mobile-dark-overview", 390, 844, "dark", "/", None),
    ("mobile-dark-messages", 390, 844, "dark", "/messages", None),
    ("mobile-dark-chat", 390, 844, "dark", f"/chat/{CHAT_ID}", None),
    ("mobile-dark-settings", 390, 844, "dark", "/settings", None),
    ("mobile-dark-nav", 390, 844, "dark", "/", "nav"),
    ("mobile-dark-local", 390, 844, "dark", "/local", None),
    ("mobile-light-overview", 390, 844, "light", "/", None),
    ("mobile-light-messages", 390, 844, "light", "/messages", None),
    ("mobile-light-chat", 390, 844, "light", f"/chat/{CHAT_ID}", None),
    ("mobile-light-local", 390, 844, "light", "/local", None),
]


def _launch_chromium(playwright, args: list[str]):
    kwargs: dict = {"headless": True, "args": args}
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if executable:
        kwargs["executable_path"] = executable
    return playwright.chromium.launch(**kwargs)


def _login(page) -> None:
    page.goto(BASE_URL + "/login", wait_until="networkidle")
    page.locator("#login-username").fill(ADMIN_USER)
    page.locator("#login-password").fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.wait_for_url(BASE_URL + "/", timeout=20000)
    page.wait_for_timeout(500)


def _prepare_page(page, message_id: int, route: str, action: str | None) -> None:
    target = f"/m/{message_id}" if route == "detail" else route
    page.goto(BASE_URL + target, wait_until="networkidle")
    page.wait_for_timeout(500)
    if action == "search":
        search = page.locator('input[type="search"]')
        search.fill("baseline")
        page.wait_for_timeout(700)
    elif action == "nav":
        page.get_by_role("button", name="Open navigation", exact=True).click()
        page.wait_for_timeout(300)
    elif action == "shares":
        page.get_by_role("tab", name="Shares", exact=True).click()
        page.wait_for_timeout(500)
    page.evaluate(
        """
        () => {
          const style = document.createElement('style');
          style.textContent = '*{animation:none!important;transition:none!important;caret-color:transparent!important}';
          document.head.appendChild(style);
        }
        """
    )
    page.evaluate(
        """
        () => {
          const scroller = document.querySelector('.chat-scroller');
          if (scroller) scroller.scrollTop = 0;
          if (document.fonts) document.fonts.ready;
        }
        """
    )
    page.wait_for_timeout(300)


def _normalize_aria(text: str) -> str:
    import re

    normalized = re.sub(r"\b\d+(?:\.\d+)?\s*(?:B|KB|MB|GB|TB)\b", "<size>", text)
    normalized = re.sub(
        r"\b\d{1,2}/\d{1,2}/\d{4},\s*\d{1,2}:\d{2}:\d{2}\s*[AP]M\b",
        "<time>",
        normalized,
    )
    normalized = re.sub(r"\b\d{1,3}%\b", "<percent>", normalized)
    normalized = re.sub(r"(free of <size> )\d+", r"\1<percent>", normalized)
    return "\n".join(line.rstrip() for line in normalized.strip().splitlines()) + "\n"


def _compare_image(baseline: Path, actual: Path, diff_path: Path, threshold: float) -> bool:
    expected = Image.open(baseline).convert("RGB")
    received = Image.open(actual).convert("RGB")
    if expected.size != received.size:
        raise AssertionError(f"size mismatch: {expected.size} != {received.size}")
    diff = ImageChops.difference(expected, received)
    pixels = diff.get_flattened_data() if hasattr(diff, "get_flattened_data") else diff.getdata()
    changed = sum(1 for pixel in pixels if max(pixel) > 16)
    ratio = changed / max(1, expected.width * expected.height)
    if ratio <= threshold:
        return True
    diff.save(diff_path)
    raise AssertionError(f"pixel diff {ratio:.4%} > {threshold:.4%}")


def _stabilize_db(data_dir: Path) -> None:
    import sqlite3

    db_path = data_dir / "db" / "vaultpup.db"
    conn = sqlite3.connect(str(db_path), timeout=10)
    try:
        conn.execute("DELETE FROM jobs WHERE type = 'avatar'")
        conn.commit()
    finally:
        conn.close()


def _run_browser(
    base: str,
    message_id: int,
    artifacts: Path,
    *,
    update: bool,
    threshold: float,
    only: set[str] | None = None,
) -> None:
    from playwright.sync_api import sync_playwright

    baseline_dir = BASELINE_DIR
    baseline_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    with sync_playwright() as playwright:
        browser = _launch_chromium(
            playwright,
            ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--font-render-hinting=none"],
        )
        for name, width, height, theme, route, action in CASES:
            if only and name not in only:
                continue
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=1,
                locale="en-US",
                color_scheme=theme,
                reduced_motion="reduce",
                service_workers="block",
            )
            context.add_init_script(
                f"localStorage.setItem('vaultpup.theme','{theme}');"
                "localStorage.setItem('vaultpup.locale','en');"
                "localStorage.setItem('vaultpup.chat.wallpaper','grid');"
                "localStorage.setItem('vaultpup.chat.density','comfortable');"
            )
            page = context.new_page()
            try:
                _login(page)
                _prepare_page(page, message_id, route, action)
                png_path = baseline_dir / f"{name}.png"
                aria_path = baseline_dir / f"{name}.aria.yml"
                actual_png = artifacts / f"{name}.png"
                page.screenshot(path=str(actual_png), full_page=False)
                aria = _normalize_aria(page.aria_snapshot())
                if update:
                    shutil.copyfile(actual_png, png_path)
                    aria_path.write_text(aria, encoding="utf-8")
                else:
                    if not png_path.is_file():
                        raise AssertionError(f"missing baseline {png_path.name}; run --update")
                    if not aria_path.is_file():
                        raise AssertionError(f"missing ARIA baseline {aria_path.name}; run --update")
                    _compare_image(
                        png_path,
                        actual_png,
                        artifacts / f"{name}.diff.png",
                        threshold,
                    )
                    expected_aria = aria_path.read_text(encoding="utf-8")
                    if aria != expected_aria:
                        (artifacts / f"{name}.aria.yml").write_text(aria, encoding="utf-8")
                        raise AssertionError("ARIA snapshot changed")
                _log(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {exc}", flush=True)
                try:
                    page.screenshot(path=str(artifacts / f"{name}.failure.png"), full_page=True)
                except Exception:
                    pass
            finally:
                context.close()
        browser.close()
    if failed:
        raise SystemExit(f"{failed} visual regression case(s) failed; artifacts: {artifacts}")
    print(f"\nVisual regression passed ({len(CASES)} cases).", flush=True)


def _keyboard_checks(base: str, message_id: int) -> None:
    from playwright.sync_api import sync_playwright

    checks: list[tuple[str, bool]] = []
    with sync_playwright() as playwright:
        browser = _launch_chromium(
            playwright,
            ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            color_scheme="dark",
            reduced_motion="reduce",
        )
        context.add_init_script(
            "localStorage.setItem('vaultpup.theme','dark');"
            "localStorage.setItem('vaultpup.locale','en');"
        )
        page = context.new_page()
        _login(page)
        page.keyboard.press("Tab")
        active = page.evaluate("() => document.activeElement?.textContent?.trim() || ''")
        checks.append(("skip link is first focus target", "Skip to content" in active))
        page.keyboard.press("Control+k")
        checks.append(("command palette opens", page.get_by_role("dialog").count() == 1))
        page.keyboard.press("Escape")
        try:
            page.get_by_role("dialog").wait_for(state="detached", timeout=3000)
        except Exception:
            pass
        checks.append(("command palette closes", page.get_by_role("dialog").count() == 0))
        page.goto(f"{base}/chat/{CHAT_ID}", wait_until="networkidle")
        page.wait_for_timeout(400)
        page.keyboard.press("Control+f")
        page.wait_for_timeout(250)
        search_input = page.locator("#chat-search input")
        checks.append(("chat search opens", search_input.count() == 1))
        checks.append(("chat search receives focus", bool(search_input.evaluate("el => el === document.activeElement"))))
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        checks.append(("chat search closes", page.locator("#chat-search").count() == 0))
        card = page.locator("article").filter(has_text="Searchable baseline note").first
        card.focus()
        page.keyboard.press("m")
        page.wait_for_timeout(150)
        checks.append(("message menu opens by keyboard", page.get_by_role("menu").count() == 1))
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        checks.append(("message menu closes", page.get_by_role("menu").count() == 0))
        context.close()
        browser.close()
    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("PASS " if ok else "FAIL ") + name, flush=True)
    if failed:
        raise AssertionError("keyboard regression failed: " + ", ".join(failed))
    print(f"\nKeyboard/accessibility regression passed ({len(checks)} checks).", flush=True)


def main() -> int:
    global BASE_URL
    parser = argparse.ArgumentParser(description="VaultPup pixel/ARIA visual regression")
    parser.add_argument("--update", action="store_true", help="write baselines instead of comparing")
    parser.add_argument("--artifacts", default=os.environ.get("VAULTPUP_VISUAL_ARTIFACTS", ""))
    parser.add_argument("--timeout", type=float, default=40)
    parser.add_argument("--threshold", type=float, default=0.0035, help="allowed changed-pixel ratio")
    parser.add_argument("--case", action="append", default=[], help="only run named case(s)")
    args = parser.parse_args()

    artifacts = Path(args.artifacts) if args.artifacts else Path(tempfile.mkdtemp(prefix="vaultpup-visual-artifacts-"))
    artifacts.mkdir(parents=True, exist_ok=True)
    data_dir = Path(tempfile.mkdtemp(prefix="vaultpup-visual-data-"))
    port = _free_port()
    proc = None
    log_file = None
    try:
        _prepare_frontend()
        message_id = _seed(data_dir)
        proc, log_file, log_path = _start_server(data_dir, port, artifacts, args.timeout)
        _stabilize_db(data_dir)
        BASE_URL = f"http://127.0.0.1:{port}"
        _run_browser(
            BASE_URL,
            message_id,
            artifacts,
            update=args.update,
            threshold=args.threshold,
            only=set(args.case) if args.case else None,
        )
        _keyboard_checks(BASE_URL, message_id)
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        _stop_server(proc, log_file)
        shutil.rmtree(data_dir, ignore_errors=True)
    return 0


BASE_URL = ""

if __name__ == "__main__":
    raise SystemExit(main())
