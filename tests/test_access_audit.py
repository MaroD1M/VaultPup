from __future__ import annotations

import csv
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.access import pending as pending_mod
from vaultpup.web import settings_routes
from vaultpup.web.access_routes import router as access_router
from vaultpup.web.auth import require_user
from vaultpup.web.settings_routes import router as settings_router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(settings_router)
    app.include_router(access_router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


async def _no_restart(*, verify: bool = False) -> bool:
    return True


def _rows(action: str | None = None):
    return pending_mod.list_audit(500, action=action)


def test_settings_update_audits_keys_without_values(client: TestClient):
    response = client.put(
        "/api/settings",
        json={
            "page_size": 33,
            "language": "en",
            "bot_token": "plain-secret-token",
            "unknown_key": "plain-secret-value",
        },
    )

    assert response.status_code == 200
    rows = _rows("settings.update")
    assert len(rows) == 1
    detail = rows[0].detail or ""
    assert rows[0].actor == "tester"
    assert "page_size" in detail
    assert "language" in detail
    assert "bot_token" in detail
    assert "unknown_key" in detail
    assert "plain-secret-token" not in detail
    assert "plain-secret-value" not in detail
    assert "33" not in detail


def test_settings_secrets_audit_only_key_names(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings_routes, "_restart_after_change", _no_restart)

    response = client.put(
        "/api/settings/secrets",
        json={
            "bot_token": "super-secret-token",
            "api_id": "123456",
            "api_hash": "super-secret-hash",
        },
    )

    assert response.status_code == 200
    rows = _rows("settings.secrets.update")
    assert len(rows) == 1
    detail = rows[0].detail or ""
    assert rows[0].target == "secrets"
    assert "bot_token" in detail
    assert "api_id" in detail
    assert "api_hash" in detail
    assert "super-secret-token" not in detail
    assert "super-secret-hash" not in detail
    assert "123456" not in detail


def test_proxy_and_import_audit_are_masked(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings_routes, "_restart_after_change", _no_restart)
    monkeypatch.setattr(settings_routes, "proxychains_binary", lambda: "/usr/bin/proxychains4")

    proxy = client.put(
        "/api/settings/proxy",
        json={"url": "socks5://proxy-user:proxy-pass@proxy.example:1080"},
    )
    assert proxy.status_code == 200
    set_rows = _rows("settings.proxy.set")
    assert len(set_rows) == 1
    set_detail = set_rows[0].detail or ""
    assert "proxy.example:1080" in set_detail
    assert "proxy-user" not in set_detail
    assert "proxy-pass" not in set_detail

    cleared = client.delete("/api/settings/proxy")
    assert cleared.status_code == 200
    assert len(_rows("settings.proxy.clear")) == 1

    imported = client.post(
        "/api/settings/import",
        json={"settings": {"page_size": 44, "bot_token": "import-secret"}},
    )
    assert imported.status_code == 200
    import_rows = _rows("settings.import")
    assert len(import_rows) == 1
    import_detail = import_rows[0].detail or ""
    assert "page_size" in import_detail
    assert "bot_token" in import_detail
    assert "import-secret" not in import_detail


def test_audit_filters_and_pagination(client: TestClient):
    for index in range(7):
        pending_mod.audit(
            "test.action" if index % 2 else "other.action",
            actor="alice" if index < 4 else "bob",
            target=f"target-{index}",
            detail=f"detail-{index}",
        )

    first = client.get(
        "/api/access/audit",
        params={"action": "test.action", "limit": 2, "offset": 0},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["total"] == 3
    assert len(first_body["items"]) == 2
    assert first_body["next_offset"] == 2
    assert all(item["action"] == "test.action" for item in first_body["items"])

    second = client.get(
        "/api/access/audit",
        params={"action": "test.action", "limit": 2, "offset": 2},
    )
    second_body = second.json()
    assert len(second_body["items"]) == 1
    assert second_body["next_offset"] is None

    actor = client.get("/api/access/audit", params={"actor": "alice"})
    actor_body = actor.json()
    assert actor_body["total"] == 4
    assert all(item["actor"] == "alice" for item in actor_body["items"])

    searched = client.get("/api/access/audit", params={"q": "detail-3"})
    searched_body = searched.json()
    assert searched_body["total"] == 1
    assert searched_body["items"][0]["target"] == "target-3"

    legacy = pending_mod.list_audit(2)
    assert len(legacy) == 2


def test_audit_csv_export_filters_and_escapes(client: TestClient):
    pending_mod.audit(
        "test.action", actor="alice", target="target,one", detail="=SUM(1,1)",
    )
    pending_mod.audit("other.action", actor="bob", target="plain", detail="normal")

    response = client.get("/api/access/audit/export", params={"action": "test.action"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    text = response.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["created_at", "actor", "action", "target", "detail"]
    assert len(rows) == 2
    assert rows[1][1] == "alice"
    assert rows[1][2] == "test.action"
    assert rows[1][3] == "target,one"
    assert rows[1][4] == "'=SUM(1,1)"


def test_rules_include_display_name_and_avatar_fields(client: TestClient):
    from vaultpup.db.models import Account, Chat, Message
    from vaultpup.db.session import session_scope

    with session_scope() as db:
        account = Account(kind="bot", telegram_id=1, display_name="Bot")
        db.add(account)
        db.flush()
        db.add(Chat(
            account_id=account.id, tg_chat_id=-1001, type="channel",
            title="Tech News", username="technews",
        ))
        db.add(Message(
            account_id=account.id, tg_chat_id=42, tg_message_id=1,
            source="forward", sender_id=42, sender_name="Alice",
            content_type="text",
        ))

    channel_rule = pending_mod.add_rule("channel", -1001, "allow", actor="tester")
    user_rule = pending_mod.add_rule("user", 42, "allow", actor="tester")
    manual_rule = pending_mod.add_rule(
        "chat", 777, "allow", title="Manual Title", actor="tester",
    )
    chat_fallback = pending_mod.add_rule("chat", 999, "allow", actor="tester")
    user_fallback = pending_mod.add_rule("user", 888, "allow", actor="tester")

    response = client.get("/api/access/rules")

    assert response.status_code == 200
    items = {item["id"]: item for item in response.json()["items"]}
    assert items[channel_rule]["display_name"] == "Tech News"
    assert items[channel_rule]["username"] == "technews"
    assert items[channel_rule]["avatar_kind"] == "chat"
    assert items[channel_rule]["avatar_id"] == -1001
    assert items[user_rule]["display_name"] == "Alice"
    assert items[user_rule]["avatar_kind"] == "user"
    assert items[user_rule]["avatar_id"] == 42
    assert items[manual_rule]["display_name"] == "Manual Title"
    assert items[chat_fallback]["display_name"] == "chat #999"
    assert items[user_fallback]["display_name"] == "user #888"


def test_admin_ids_accept_whitespace_and_dedupe(client: TestClient):
    response = client.put(
        "/api/settings",
        json={"admin_tg_id": "123, 456;789 123\n1011"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["admin_tg_ids"] == [123, 456, 789, 1011]
    assert body["admin_tg_id"] == 123


def test_audit_page_sizes_and_offsets(client: TestClient):
    for index in range(105):
        pending_mod.audit("test.page", actor="alice", target=f"target-{index}")

    first = client.get("/api/access/audit", params={"limit": 20, "offset": 0})
    first_body = first.json()
    assert first.status_code == 200
    assert len(first_body["items"]) == 20
    assert first_body["total"] == 105
    assert first_body["next_offset"] == 20

    middle = client.get("/api/access/audit", params={"limit": 50, "offset": 50})
    middle_body = middle.json()
    assert len(middle_body["items"]) == 50
    assert middle_body["next_offset"] == 100

    last = client.get("/api/access/audit", params={"limit": 100, "offset": 100})
    last_body = last.json()
    assert len(last_body["items"]) == 5
    assert last_body["next_offset"] is None


def test_audit_category_filter(client: TestClient):
    pending_mod.audit("settings.update", actor="alice", target="settings")
    pending_mod.audit("message.trash", actor="alice", target="message:1")
    pending_mod.audit("security.ignore", actor="alice", target="security:1")

    settings = client.get("/api/access/audit", params={"category": "settings"}).json()
    assert settings["total"] == 1
    assert settings["items"][0]["action"] == "settings.update"

    messages = client.get("/api/access/audit", params={"category": "message"}).json()
    assert messages["total"] == 1
    assert messages["items"][0]["action"] == "message.trash"

    security = client.get("/api/access/audit", params={"category": "security"}).json()
    assert security["total"] == 1
