#!/usr/bin/env python3
"""Render README screenshots from deterministic synthetic data."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "e2e"))

import visual_regression as visual  # noqa: E402
from smoke import _free_port, _prepare_frontend, _start_server, _stop_server  # noqa: E402

CASES = [
    ("chat.png", 1440, 900, "dark", "/messages", None),
    ("overview.png", 1440, 900, "dark", "/", None),
    ("local.png", 1440, 900, "dark", "/local", None),
    ("collect.png", 1440, 900, "dark", "/c/visual-collection-link-token-2026", None),
    ("library-shares.png", 1440, 900, "dark", "/library", "shares"),
    ("search.png", 1440, 900, "dark", "/search", "search"),
    ("inspector.png", 1440, 900, "dark", "detail", None),
    ("settings.png", 1440, 900, "dark", "/settings", None),
    ("security.png", 1440, 900, "dark", "/access?tab=security", None),
    ("account.png", 1440, 900, "dark", "/settings?tab=account", None),
    ("chat-detail.png", 1440, 900, "dark", "chat", None),
    ("context-menu.png", 1440, 900, "dark", "chat", "menu"),
    ("chat-light.png", 1440, 900, "light", "/messages", None),
    ("settings-light.png", 1440, 900, "light", "/settings", None),
    ("mobile-overview.png", 390, 844, "dark", "/", None),
    ("mobile-chat.png", 390, 844, "dark", "chat", None),
    ("mobile-nav.png", 390, 844, "dark", "/", "nav"),
]


def _normalize_scroll(page) -> None:
    page.evaluate(
        """
        () => {
          const scroller = document.querySelector('.chat-scroller');
          if (scroller) scroller.scrollTop = 0;
          if (document.fonts) document.fonts.ready;
        }
        """
    )


def _prepare(page, message_id: int, route: str, action: str | None) -> None:
    if route == "detail":
        target = f"/m/{message_id}"
    elif route == "chat":
        target = f"/chat/{visual.CHAT_ID}"
    else:
        target = route
    page.goto(visual.BASE_URL + target, wait_until="networkidle")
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
    if action == "search":
        page.locator('input[type="search"]').fill("baseline")
        page.wait_for_timeout(700)
    elif action == "nav":
        page.get_by_role("button", name="Open navigation", exact=True).click()
        page.wait_for_timeout(300)
    elif action == "shares":
        page.get_by_role("button", name="Shares", exact=True).click()
        page.wait_for_timeout(500)
    if action == "menu":
        _normalize_scroll(page)
        page.wait_for_timeout(300)
        article = page.locator("article").filter(has_text="Searchable baseline note").first
        article.hover()
        article.get_by_role("button", name="Message actions", exact=True).click()
        page.get_by_role("menu").wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(300)
        return
    _normalize_scroll(page)
    page.wait_for_timeout(300)


def _chromium_args() -> list[str]:
    return [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--font-render-hinting=none",
    ]


def render(out: Path, timeout: float = 40) -> int:
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    artifacts = Path(tempfile.mkdtemp(prefix="vaultpup-docs-artifacts-"))
    data_dir = Path(tempfile.mkdtemp(prefix="vaultpup-docs-data-"))
    port = _free_port()
    proc = None
    log_file = None
    try:
        _prepare_frontend()
        message_id = visual._seed(data_dir)
        proc, log_file, _ = _start_server(data_dir, port, artifacts, timeout)
        visual._stabilize_db(data_dir)
        visual.BASE_URL = f"http://127.0.0.1:{port}"
        with sync_playwright() as playwright:
            browser = visual._launch_chromium(playwright, _chromium_args())
            try:
                for name, width, height, theme, route, action in CASES:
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
                        visual._login(page)
                        _prepare(page, message_id, route, action)
                        target = artifacts / name
                        page.screenshot(path=str(target), full_page=False)
                        with Image.open(target) as image:
                            image.save(out / name, "PNG", optimize=True)
                        print(f"captured {name}", flush=True)
                    finally:
                        context.close()
            finally:
                browser.close()
    finally:
        _stop_server(proc, log_file)
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(artifacts, ignore_errors=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render README screenshots from synthetic demo data"
    )
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "docs" / "screenshots")
    parser.add_argument("--timeout", type=float, default=40)
    args = parser.parse_args()
    return render(args.out, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
