#!/usr/bin/env python3
"""VaultPup Playwright smoke test.

启动临时 VAULTPUP_DATA_DIR 的 uvicorn，写入最小管理员/消息数据，然后用 headless
Chromium 覆盖登录、消息流、搜索高级筛选、批量选择/撤销、回收站、移动导航与
PWA manifest / Service Worker。

用法:
    PYTHONPATH=src python3 e2e/smoke.py
    VAULTPUP_E2E_ARTIFACTS=/tmp/vaultpup-e2e python3 e2e/smoke.py --keep

依赖 Python playwright（不是 Node playwright）；首次使用需安装浏览器：
    python3 -m pip install playwright
    python3 -m playwright install --with-deps chromium
"""

from __future__ import annotations

import argparse
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "admin"
ADMIN_PASSWORD = "e2e-password-123"
CHAT_ID = 1001
TEXT_ALPHA = "E2E alpha message"
TEXT_BETA = "E2E beta with photo"
TEXT_TRASH = "E2E trash candidate"
TEXT_PENDING = "E2E pending photo"


class SmokeFailure(RuntimeError):
    """E2E 断言失败，携带清晰的用户可读原因。"""


def log_step(message: str) -> None:
    print(f"\n==> {message}", flush=True)


def log_info(message: str) -> None:
    print(f"    {message}", flush=True)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def tail(path: Path, lines: int = 80) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def _seed(data_dir: Path) -> None:
    os.environ["VAULTPUP_DATA_DIR"] = str(data_dir)
    os.environ["VAULTPUP_FRONTEND_DIST"] = str(REPO_ROOT / "frontend" / "dist")
    src = str(REPO_ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)

    from vaultpup.db import repository
    from vaultpup.db.migrate import upgrade
    from vaultpup.db.models import Media
    from vaultpup.db.session import get_engine, session_scope
    from vaultpup.dto import MediaRef, MessageData
    from vaultpup.settings.service import get_settings_service
    from vaultpup.web.auth import hash_password

    log_step("初始化临时数据库与最小数据")
    upgrade()

    service = get_settings_service()
    service.set_admin(ADMIN_USER, hash_password(ADMIN_PASSWORD))
    service.set_plain("language", "zh")
    service.set_access_mode("personal")
    service.set_onboarded()

    account_id = repository.ensure_account("bot", 1, display_name="E2E Bot")
    now = datetime.now(timezone.utc)

    def add_message(
        tg_id: int,
        text: str,
        sender: str,
        *,
        content_type: str = "text",
        hours_ago: int = 1,
        media: list[MediaRef] | None = None,
    ) -> int:
        return repository.upsert_message(
            MessageData(
                account_id=account_id,
                source="forward",
                tg_chat_id=CHAT_ID,
                tg_message_id=tg_id,
                sender_name=sender,
                content_type=content_type,  # type: ignore[arg-type]
                text=text,
                date=now - timedelta(hours=hours_ago),
                message_link=f"https://t.me/e2e_chat/{tg_id}",
                chat_type="channel",
                chat_title="E2E Chat",
                chat_username="e2e_chat",
                media=media or [],
            )
        )

    add_message(101, TEXT_ALPHA, "Alice", hours_ago=1)
    ready_id = add_message(
        102,
        TEXT_BETA,
        "Bob",
        content_type="photo",
        hours_ago=2,
        media=[MediaRef(kind="photo", width=640, height=480, mime="image/jpeg")],
    )
    add_message(
        105,
        TEXT_PENDING,
        "Bob",
        content_type="photo",
        hours_ago=2,
        media=[MediaRef(kind="photo", width=640, height=480, mime="image/jpeg")],
    )
    blob_dir = data_dir / "media" / "blobs"
    blob_dir.mkdir(parents=True, exist_ok=True)
    blob = blob_dir / "e2e.jpg"
    from PIL import Image

    Image.new("RGB", (8, 6), (40, 120, 180)).save(blob, "JPEG")
    with session_scope() as db:
        from sqlalchemy import select

        for media in db.scalars(select(Media).where(Media.message_id == ready_id)):
            media.status = "ready"
            media.blob_path = str(blob)
            media.sha256 = "e2e"
    add_message(103, "E2E gamma message", "Alice", hours_ago=3)
    add_message(104, TEXT_TRASH, "Bob", hours_ago=4)

    get_engine().dispose()
    log_info(f"admin={ADMIN_USER} chat={CHAT_ID} data_dir={data_dir}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _server_env(data_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["VAULTPUP_DATA_DIR"] = str(data_dir)
    env["VAULTPUP_FRONTEND_DIST"] = str(REPO_ROOT / "frontend" / "dist")
    env["VAULTPUP_LOG_LEVEL"] = "INFO"
    src = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{src}{os.pathsep}{existing}" if existing else src
    return env


def _start_server(
    data_dir: Path, port: int, artifacts: Path, timeout: float
) -> tuple[subprocess.Popen, object, Path]:
    log_path = artifacts / "server.log"
    log_file = log_path.open("w", encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "vaultpup.web.app:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "info",
    ]
    log_step("启动 uvicorn")
    log_info(" ".join(command))
    proc = subprocess.Popen(
        command,
        cwd=str(REPO_ROOT),
        env=_server_env(data_dir),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SmokeFailure(
                f"uvicorn 提前退出（code={proc.returncode}）：\n{tail(log_path)}"
            )
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", "/healthz")
            response = conn.getresponse()
            response.read()
            if response.status == 200:
                log_info(f"健康检查通过: {base}/healthz")
                return proc, log_file, log_path
        except (http.client.HTTPException, OSError, TimeoutError):
            pass
        finally:
            conn.close()
        time.sleep(0.25)
    raise SmokeFailure(f"等待 uvicorn /healthz 超时：\n{tail(log_path)}")


def _stop_server(proc: subprocess.Popen | None, log_file: object | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    if log_file is not None:
        try:
            log_file.close()  # type: ignore[attr-defined]
        except OSError:
            pass


def _dump_failure(
    page: object,
    artifacts: Path,
    console_lines: list[str],
    page_errors: list[str],
    request_failures: list[str],
) -> None:
    print("\n--- 浏览器控制台 ---", flush=True)
    for line in console_lines[-50:]:
        print(line, flush=True)
    if page_errors:
        print("\n--- 页面异常 ---", flush=True)
        for line in page_errors[-50:]:
            print(line, flush=True)
    if request_failures:
        print("\n--- 失败请求 ---", flush=True)
        for line in request_failures[-50:]:
            print(line, flush=True)
    try:
        print(f"\n当前 URL: {page.url}", flush=True)  # type: ignore[attr-defined]
        screenshot = artifacts / "failure.png"
        page.screenshot(path=str(screenshot), full_page=True)  # type: ignore[attr-defined]
        print(f"失败截图: {screenshot}", flush=True)
        html = artifacts / "failure.html"
        html.write_text(page.content(), encoding="utf-8")  # type: ignore[attr-defined]
        print(f"失败页面: {html}", flush=True)
    except Exception as exc:  # noqa: BLE001 - 诊断失败不覆盖原始异常
        print(f"保存失败现场时出错: {exc}", flush=True)


def _confirm_dialog(page) -> None:
    from playwright.sync_api import expect

    dialog = page.get_by_role("dialog").filter(has_text="确认操作").last
    if dialog.count() == 0:
        dialog = page.get_by_role("dialog").last
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="确认", exact=True).click()
    expect(dialog).to_be_hidden()


def _launch_chromium(playwright, args: list[str]):
    kwargs: dict = {"headless": True, "args": args}
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if executable:
        kwargs["executable_path"] = executable
    return playwright.chromium.launch(**kwargs)


def _run_browser(base: str, artifacts: Path, timeout: float) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError as exc:  # pragma: no cover - 环境缺失时给出明确指引
        raise SmokeFailure(
            "未安装 Python playwright。请执行：\n"
            "  python3 -m pip install playwright\n"
            "  python3 -m playwright install --with-deps chromium"
        ) from exc

    console_lines: list[str] = []
    page_errors: list[str] = []
    request_failures: list[str] = []

    with sync_playwright() as playwright:
        browser = _launch_chromium(
            playwright,
            [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--no-proxy-server",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="zh-CN",
            accept_downloads=True,
        )
        page = context.new_page()
        page.set_default_timeout(timeout * 1000)
        page.on("console", lambda msg: console_lines.append(f"[{msg.type}] {msg.text}"))
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.on(
            "requestfailed",
            lambda req: request_failures.append(
                f"{req.method} {req.url} -> {req.failure}"
            ),
        )

        try:
            log_step("登录与深链回跳")
            page.goto(f"{base}/m/1", wait_until="domcontentloaded")
            page.wait_for_url(
                re.compile(rf"^{re.escape(base)}/login\?redirect="),
                timeout=timeout * 1000,
            )
            page.locator("input").first.fill(ADMIN_USER)
            page.locator('input[type="password"]').fill(ADMIN_PASSWORD)
            page.get_by_role("button", name="登录", exact=True).click()
            page.wait_for_url(
                re.compile(rf"^{re.escape(base)}/m/1$"), timeout=timeout * 1000
            )
            expect(
                page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True)
            ).to_be_visible()

            log_step("概览")
            page.goto(f"{base}/", wait_until="domcontentloaded")
            expect(page.get_by_role("heading", name="概览", exact=True)).to_be_visible()

            log_step("消息流")
            page.goto(f"{base}/messages", wait_until="domcontentloaded")
            expect(page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True)).to_be_visible()
            expect(page.locator("#main-content").get_by_text(TEXT_BETA, exact=True)).to_be_visible()
            expect(page.get_by_text("E2E Chat", exact=True).first).to_be_visible()

            log_step("搜索高级筛选")
            page.get_by_role("link", name="搜索", exact=True).click()
            page.wait_for_url(re.compile(r"/search$"), timeout=timeout * 1000)
            page.locator('input[type="search"]').fill("E2E")
            alpha = page.locator("article").filter(has_text=TEXT_ALPHA)
            beta = page.locator("article").filter(has_text=TEXT_BETA)
            expect(alpha).to_have_count(1)
            expect(beta).to_have_count(1)

            page.get_by_role("button", name="高级筛选", exact=True).click()
            media_select = page.locator('select:has(option[value="yes"])')
            media_select.select_option("yes")
            expect(beta).to_have_count(1)
            expect(alpha).to_have_count(0)

            sender_input = page.get_by_placeholder("姓名包含…")
            sender_input.fill("Alice")
            expect(page.get_by_text("没有找到匹配的消息。", exact=True)).to_be_visible()
            sender_input.fill("")
            media_select.select_option("")
            expect(alpha).to_have_count(1)

            log_step("搜索语法")
            page.locator('input[type="search"]').fill("type:bogus")
            expect(
                page.get_by_text("部分语法未识别", exact=False).first
            ).to_be_visible()
            page.locator('input[type="search"]').fill("type:photo E2E")
            expect(beta).to_have_count(1)
            expect(alpha).to_have_count(0)
            page.locator('input[type="search"]').fill("E2E")

            log_step("聊天内搜索 / 消息菜单 / 深链")
            page.goto(f"{base}/chat/{CHAT_ID}", wait_until="domcontentloaded")
            expect(page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True)).to_be_visible()
            page.get_by_role("button", name="搜索", exact=True).click()
            panel = page.locator("#chat-search")
            expect(panel).to_be_visible()
            panel.locator('input[type="search"]').fill("alpha")
            panel.locator('input[type="search"]').press("Enter")
            expect(panel.get_by_text("1/1", exact=True)).to_be_visible()
            expect(panel.locator("article").filter(has_text=TEXT_ALPHA)).to_have_count(1)
            page.keyboard.press("Escape")
            expect(panel).to_have_count(0)

            scroller = page.locator(".chat-scroller")
            if scroller.count():
                scroller.evaluate(
                    "el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); }"
                )
                page.wait_for_timeout(400)
            target = page.locator("article").filter(has_text=TEXT_ALPHA).first
            target.focus()
            page.keyboard.press("m")
            menu = page.get_by_role("menu")
            expect(menu).to_be_visible()
            expect(menu.get_by_role("menuitem", name="复制文本", exact=True)).to_be_visible()
            expect(menu.get_by_role("menuitem", name="编辑本地内容", exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            expect(menu).to_have_count(0)

            target.click(button="right")
            expect(page.get_by_role("menu")).to_be_visible()
            page.get_by_role("menuitem", name="编辑本地内容", exact=True).click()
            editor = page.get_by_test_id("inline-edit-text")
            expect(editor).to_be_visible()
            editor.fill("E2E inline edit")
            page.get_by_test_id("inline-edit-save").click()
            expect(page.get_by_text("本地内容已保存", exact=True)).to_be_visible()
            page.locator("article").filter(has_text="E2E inline edit").first.click(button="right")
            page.get_by_role("menuitem", name="编辑本地内容", exact=True).click()
            page.get_by_test_id("inline-edit-revert").click()
            _confirm_dialog(page)
            expect(page.get_by_text("已恢复原文", exact=True)).to_be_visible()

            beta_card = page.locator("article").filter(has_text=TEXT_BETA).first
            beta_card.click(button="right")
            page.get_by_role("menuitem", name="移入回收站", exact=True).click()
            _confirm_dialog(page)
            undo = page.get_by_role("button", name="撤销（1）", exact=True)
            expect(undo).to_be_visible()
            undo.click()
            expect(beta_card).to_be_visible()

            with page.expect_response(
                lambda response: "/api/settings" in response.url
                and response.request.method == "GET"
            ):
                page.goto(f"{base}/settings", wait_until="domcontentloaded")
            base_url = page.locator("#settings-public-base-url")
            expect(base_url).to_be_visible()
            base_url.fill("https://vault.example.com")
            expect(base_url).to_have_value("https://vault.example.com")
            save = page.get_by_role("button", name="保存", exact=True)
            expect(save).to_be_enabled()
            save.click()
            expect(page.get_by_text("已保存设置", exact=True)).to_be_visible()

            page.get_by_role("tab", name="媒体", exact=True).click()
            mask = page.locator("#settings-mask-all-media")
            expect(mask).not_to_be_checked()
            mask.check()
            media_save = page.get_by_role("button", name="保存", exact=True)
            expect(media_save).to_be_enabled()
            media_save.click()
            expect(page.get_by_text("媒体设置已保存", exact=True)).to_be_visible()

            page.goto(f"{base}/messages", wait_until="domcontentloaded")
            beta_card = page.locator("article").filter(has_text=TEXT_BETA).first
            expect(beta_card.locator(".spoiler-overlay")).to_have_count(1)
            pending_card = page.locator("article").filter(has_text=TEXT_PENDING).first
            expect(pending_card.get_by_text("媒体处理中…", exact=True)).to_be_visible()
            expect(pending_card.locator(".spoiler-overlay")).to_have_count(0)

            page.goto(f"{base}/settings", wait_until="domcontentloaded")
            page.get_by_role("tab", name="媒体", exact=True).click()
            mask = page.locator("#settings-mask-all-media")
            expect(mask).to_be_checked()
            mask.uncheck()
            media_save = page.get_by_role("button", name="保存", exact=True)
            expect(media_save).to_be_enabled()
            media_save.click()
            expect(page.get_by_text("媒体设置已保存", exact=True)).to_be_visible()
            page.goto(f"{base}/messages", wait_until="domcontentloaded")
            beta_card = page.locator("article").filter(has_text=TEXT_BETA).first
            expect(beta_card.locator(".spoiler-overlay")).to_have_count(0)
            expect(pending_card.locator(".spoiler-overlay")).to_have_count(0)

            message_id = page.evaluate(
                "async () => {"
                "  const r = await fetch('/api/search?q=E2E%20alpha');"
                "  const d = await r.json();"
                "  return d.items[0].id;"
                "}"
            )
            page.goto(f"{base}/m/{message_id}", wait_until="domcontentloaded")
            expect(page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True)).to_be_visible()
            page.get_by_role("tab", name="更多", exact=True).click()
            page.get_by_role("button", name="编辑本地内容", exact=True).click()
            page.get_by_test_id("local-edit-text").fill("E2E local edited")
            page.get_by_test_id("local-edit-save").click()
            expect(page.get_by_text("本地已修改", exact=False)).to_be_visible()
            page.get_by_test_id("local-edit-revert").click()
            _confirm_dialog(page)
            expect(page.get_by_text("已恢复原文", exact=True)).to_be_visible()
            expect(page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True).first).to_be_visible()

            log_step("访问控制标签与聊天壁纸")
            page.goto(f"{base}/access?tab=rules", wait_until="domcontentloaded")
            expect(page.get_by_text("白名单规则", exact=True)).to_be_visible()
            expect(page.get_by_text("访问模式", exact=True)).to_be_visible()

            page.evaluate("localStorage.setItem('vaultpup.chat.wallpaper','dots')")
            page.goto(f"{base}/messages", wait_until="domcontentloaded")
            expect(page.locator(".chat-stage")).to_have_count(1)
            assert "circle" in page.locator(".chat-stage").evaluate(
                "el => getComputedStyle(el).backgroundImage"
            )
            page.goto(f"{base}/chat/{CHAT_ID}", wait_until="domcontentloaded")
            assert "circle" in page.locator(".chat-stage").evaluate(
                "el => getComputedStyle(el).backgroundImage"
            )

            log_step("批量选择 / 移入回收站 / 撤销")
            page.get_by_role("link", name="消息流", exact=True).click()
            page.wait_for_url(re.compile(rf"^{re.escape(base)}/messages$"), timeout=timeout * 1000)
            expect(page.locator("#main-content").get_by_text(TEXT_TRASH, exact=True)).to_be_visible()
            page.get_by_role("button", name="批量", exact=True).click()
            expect(page.get_by_text("已选 0 条", exact=True)).to_be_visible()

            target = page.locator("article").filter(has_text=TEXT_TRASH).first
            target.locator('input[type="checkbox"]').check()
            expect(page.get_by_text("已选 1 条", exact=True)).to_be_visible()

            page.get_by_role("button", name="移入回收站", exact=True).click()
            _confirm_dialog(page)
            expect(page.get_by_text("已移入回收站 1 条", exact=True)).to_be_visible()
            undo = page.get_by_role("button", name=re.compile(r"撤销（1）"))
            expect(undo).to_be_visible()
            undo.click()
            expect(page.get_by_text("已恢复删除的消息", exact=True)).to_be_visible()
            expect(page.locator("article").filter(has_text=TEXT_TRASH).first).to_be_visible()

            # 删除成功后会退出批量模式；撤销恢复后需重新进入。
            page.get_by_role("button", name="批量", exact=True).click()
            target = page.locator("article").filter(has_text=TEXT_TRASH).first
            target.locator('input[type="checkbox"]').check()
            expect(page.get_by_text("已选 1 条", exact=True)).to_be_visible()
            page.get_by_role("button", name="移入回收站", exact=True).click()
            _confirm_dialog(page)
            expect(page.locator("article:visible").filter(has_text=TEXT_TRASH)).to_have_count(0)

            log_step("回收站恢复")
            page.get_by_role("link", name="回收站", exact=True).click()
            page.wait_for_url(re.compile(r"/trash$"), timeout=timeout * 1000)
            trashed = page.locator("article").filter(has_text=TEXT_TRASH).first
            expect(trashed).to_be_visible()
            trashed.get_by_role("button", name="恢复", exact=True).click()
            expect(page.get_by_text("已恢复", exact=True)).to_be_visible()
            expect(page.get_by_text("回收站为空。", exact=True)).to_be_visible()

            log_step("移动导航")
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(f"{base}/messages", wait_until="domcontentloaded")
            expect(
                page.locator("#main-content").get_by_text(TEXT_ALPHA, exact=True)
            ).to_be_visible()
            mobile_card = page.locator("article").filter(has_text=TEXT_ALPHA).first
            mobile_card.dispatch_event(
                "pointerdown",
                {"pointerType": "touch", "button": 0, "clientX": 120, "clientY": 320},
            )
            page.wait_for_timeout(650)
            mobile_card.dispatch_event(
                "pointerup",
                {"pointerType": "touch", "button": 0, "clientX": 120, "clientY": 320},
            )
            mobile_menu = page.get_by_role("menu")
            expect(mobile_menu).to_be_visible()
            menu_box = mobile_menu.bounding_box()
            check(
                menu_box is not None and menu_box["width"] >= 380,
                f"移动端菜单未铺满底部: {menu_box}",
            )
            check(
                menu_box is not None
                and abs(menu_box["y"] + menu_box["height"] - 844) < 2,
                f"移动端菜单未贴底: {menu_box}",
            )
            page.keyboard.press("Escape")
            expect(mobile_menu).to_have_count(0)

            page.get_by_role("button", name="打开导航", exact=True).click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible()
            dialog.get_by_role("link", name="搜索", exact=True).click()
            page.wait_for_url(re.compile(r"/search$"), timeout=timeout * 1000)
            expect(page.get_by_role("dialog")).to_be_hidden()
            page.set_viewport_size({"width": 1280, "height": 900})

            log_step("PWA manifest / Service Worker")
            page.goto(f"{base}/", wait_until="load")
            check(
                page.locator('link[rel="manifest"]').count() > 0,
                "index.html 缺少 <link rel=\"manifest\">",
            )
            manifest = context.request.get(f"{base}/manifest.webmanifest")
            check(manifest.ok, f"manifest 请求失败: HTTP {manifest.status}")
            data = manifest.json()
            check(data.get("name") == "VaultPup", f"manifest name 异常: {data.get('name')}")
            check(data.get("display") == "standalone", "manifest display 不是 standalone")
            check(bool(data.get("icons")), "manifest 缺少 icons")

            sw = context.request.get(f"{base}/sw.js")
            check(sw.ok, f"Service Worker 请求失败: HTTP {sw.status}")
            check(len(sw.text()) > 0, "Service Worker 内容为空")

            deadline = time.time() + timeout
            registered = False
            while time.time() < deadline:
                registered = bool(
                    page.evaluate(
                        "async () => {"
                        "  if (!('serviceWorker' in navigator)) return false;"
                        "  const reg = await navigator.serviceWorker.getRegistration();"
                        "  return !!reg;"
                        "}"
                    )
                )
                if registered:
                    break
                page.wait_for_timeout(500)
            check(registered, "Service Worker 未注册（navigator.serviceWorker.getRegistration 为空）")
            log_info("PWA manifest 与 Service Worker 正常")
        except Exception:
            _dump_failure(page, artifacts, console_lines, page_errors, request_failures)
            raise
        finally:
            browser.close()


def _prepare_frontend() -> None:
    index = REPO_ROOT / "frontend" / "dist" / "index.html"
    if index.is_file():
        log_info(f"复用已有前端构建: {index}")
        return
    npm = shutil.which("npm")
    if npm is None:
        raise SmokeFailure(
            "frontend/dist/index.html 不存在且找不到 npm；"
            "请先执行 cd frontend && npm ci && npm run build"
        )
    log_step("构建前端（frontend/dist 缺失）")
    subprocess.run([npm, "ci"], cwd=str(REPO_ROOT / "frontend"), check=True)
    subprocess.run([npm, "run", "build"], cwd=str(REPO_ROOT / "frontend"), check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VaultPup Playwright E2E smoke")
    parser.add_argument("--keep", action="store_true", help="保留下载临时数据目录用于调试")
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("VAULTPUP_E2E_TIMEOUT", "25")),
        help="单步等待秒数（默认 25）",
    )
    args = parser.parse_args(argv)

    artifacts = Path(
        os.environ.get("VAULTPUP_E2E_ARTIFACTS")
        or tempfile.mkdtemp(prefix="vaultpup-e2e-artifacts-")
    )
    artifacts.mkdir(parents=True, exist_ok=True)
    data_dir = Path(tempfile.mkdtemp(prefix="vaultpup-e2e-data-"))
    port = _free_port()
    proc: subprocess.Popen | None = None
    log_file: object | None = None
    failed = False

    try:
        _prepare_frontend()
        _seed(data_dir)
        proc, log_file, log_path = _start_server(data_dir, port, artifacts, args.timeout)
        _run_browser(f"http://127.0.0.1:{port}", artifacts, args.timeout)
        print("\nE2E smoke 通过。", flush=True)
    except SmokeFailure as exc:
        failed = True
        print(f"\n[FAIL] {exc}", file=sys.stderr, flush=True)
        log_path = artifacts / "server.log"
        if log_path.is_file():
            print("\n--- uvicorn 日志尾部 ---", file=sys.stderr, flush=True)
            print(tail(log_path), file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - 未预期异常打印完整堆栈
        failed = True
        print("\n[FAIL] 未预期异常：", file=sys.stderr, flush=True)
        traceback.print_exc()
        log_path = artifacts / "server.log"
        if log_path.is_file():
            print("\n--- uvicorn 日志尾部 ---", file=sys.stderr, flush=True)
            print(tail(log_path), file=sys.stderr, flush=True)
    finally:
        _stop_server(proc, log_file)
        if args.keep:
            print(f"\n临时数据目录: {data_dir}", flush=True)
        else:
            shutil.rmtree(data_dir, ignore_errors=True)
        if failed:
            print(f"诊断产物目录: {artifacts}", flush=True)

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
