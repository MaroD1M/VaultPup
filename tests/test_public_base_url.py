"""公开基础 URL 校验、设置导入/导出与消息深链。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.access import commands
from vaultpup.db import repository
from vaultpup.dto import MessageData
from vaultpup.settings.service import (
    build_message_deep_link,
    get_settings_service,
    message_deep_link,
    normalize_public_base_url,
)
from vaultpup.web.auth import require_user
from vaultpup.web.settings_routes import router


def test_normalize_public_base_url():
    assert normalize_public_base_url(None) is None
    assert normalize_public_base_url(123) is None
    assert normalize_public_base_url("") == ""
    assert normalize_public_base_url("   ") == ""
    assert normalize_public_base_url("https://example.com") == "https://example.com"
    assert normalize_public_base_url(" http://example.com/tg/ ") == "http://example.com/tg"
    assert normalize_public_base_url("https://example.com///") == "https://example.com"
    for invalid in (
        "example.com",
        "ftp://example.com",
        "https://",
        "https://example.com/?x=1",
        "https://example.com/#frag",
        "https://exa mple.com",
    ):
        assert normalize_public_base_url(invalid) is None


def test_message_deep_link_builder():
    assert message_deep_link(42) == "/m/42"
    assert message_deep_link(42, "https://example.com/") == "https://example.com/m/42"
    assert message_deep_link(42, "https://example.com/tg") == "https://example.com/tg/m/42"
    assert message_deep_link(42, None, absolute=True) is None
    assert message_deep_link(42, "", absolute=True) is None
    assert build_message_deep_link(7, "http://localhost:8080") == "http://localhost:8080/m/7"
    assert message_deep_link(0) is None


def test_import_export_and_masked_settings_include_public_base_url():
    svc = get_settings_service()
    assert svc.get_public_base_url() is None

    result = svc.import_plain({"public_base_url": " https://vault.example.com/tg/ "})
    assert result == {"applied": ["public_base_url"], "skipped": []}
    assert svc.get_public_base_url() == "https://vault.example.com/tg"
    assert svc.export_plain()["public_base_url"] == "https://vault.example.com/tg"
    assert svc.masked_settings()["public_base_url"] == "https://vault.example.com/tg"
    assert svc.get_message_deep_link(9) == "https://vault.example.com/tg/m/9"

    invalid = svc.import_plain({"public_base_url": "ftp://vault.example.com"})
    assert invalid == {"applied": [], "skipped": ["public_base_url"]}
    assert svc.get_public_base_url() == "https://vault.example.com/tg"

    cleared = svc.import_plain({"public_base_url": ""})
    assert cleared == {"applied": ["public_base_url"], "skipped": []}
    assert svc.get_public_base_url() is None


def test_settings_api_reads_and_updates_public_base_url():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json()["public_base_url"] is None

    updated = client.put(
        "/api/settings", json={"public_base_url": "https://vault.example.com/"}
    )
    assert updated.status_code == 200
    assert updated.json()["public_base_url"] == "https://vault.example.com"

    bad = client.put("/api/settings", json={"public_base_url": "ftp://vault.example.com"})
    assert bad.status_code == 200
    assert bad.json()["public_base_url"] == "https://vault.example.com"


def _add_message(text: str) -> int:
    account = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=-1001,
            tg_message_id=1,
            content_type="text",
            text=text,
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    )


def test_recent_and_find_include_deep_links_only_when_configured():
    svc = get_settings_service()
    message_id = _add_message("deep-link-target")

    no_link_recent = commands.execute_admin_command("/recent", actor=7, lang="en")
    no_link_find = commands.execute_admin_command("/find deep-link-target", actor=7, lang="en")
    assert no_link_recent is not None and "/m/" not in no_link_recent.text
    assert no_link_find is not None and "/m/" not in no_link_find.text

    svc.set_public_base_url("https://vault.example.com")
    expected = f"https://vault.example.com/m/{message_id}"

    recent = commands.execute_admin_command("/recent", actor=7, lang="en")
    found = commands.execute_admin_command("/find deep-link-target", actor=7, lang="en")
    assert recent is not None and expected in recent.text
    assert found is not None and expected in found.text
