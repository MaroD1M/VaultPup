"""归档新消息后的管理员 Bot 通知：设置归一化与 best-effort 发送。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from vaultpup.db import repository
from vaultpup.dto import MessageData
from vaultpup.ingest import bot_ingest
from vaultpup.settings.service import get_settings_service
from vaultpup.web.settings_routes import update_settings


class FakeBot:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text, **_kwargs):
        self.calls.append((chat_id, text))
        if self.fail:
            raise RuntimeError("send failed")
        return None


@pytest.fixture(autouse=True)
def _reset_notified():
    bot_ingest._notified_message_ids.clear()
    yield
    bot_ingest._notified_message_ids.clear()


async def _answer(*_args, **_kwargs):
    return None


def _patch_bot(monkeypatch, bot):
    async def fake_get_bot():
        return bot

    monkeypatch.setattr(bot_ingest, "get_bot", fake_get_bot)


def _make_full(**overrides):
    account = repository.ensure_account("bot", 0)
    data = MessageData(
        account_id=account,
        source="forward",
        tg_chat_id=-1001,
        tg_message_id=10,
        sender_id=7,
        sender_name="Alice",
        forward_kind="channel",
        forward_name="News",
        message_link="https://t.me/news/10",
        content_type="photo",
        caption="hello world",
    )
    for key, value in overrides.items():
        setattr(data, key, value)
    return repository.get_message(repository.upsert_message(data))


def _base_message(**overrides):
    base = dict(
        chat=SimpleNamespace(id=2, type="private", username=None, title=None),
        message_id=1,
        from_user=SimpleNamespace(id=7, full_name="A", username="a"),
        date=None,
        text="hi",
        caption=None,
        entities=None,
        caption_entities=None,
        forward_origin=None,
        media_group_id=None,
        reply_to_message=None,
        message_thread_id=None,
        is_topic_message=False,
        has_media_spoiler=False,
        answer=_answer,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _photo(file_id: str, unique: str):
    return [SimpleNamespace(file_id=file_id, file_unique_id=unique, width=10, height=10, file_size=1)]


def test_setting_default_and_normalization():
    svc = get_settings_service()
    assert svc.get_notify_admin_on_ingest() is False
    assert svc.masked_settings()["notify_admin_on_ingest"] is False

    svc.set_notify_admin_on_ingest(True)
    assert svc.get_notify_admin_on_ingest() is True
    assert svc.masked_settings()["notify_admin_on_ingest"] is True

    for raw, expected in (
        ("0", False),
        ("false", False),
        ("FALSE", False),
        ("1", True),
        ("true", True),
        (" TRUE ", True),
    ):
        svc.set_notify_admin_on_ingest(raw)
        assert svc.get_notify_admin_on_ingest() is expected

    svc.set_plain("notify_admin_on_ingest", "garbage")
    assert svc.get_notify_admin_on_ingest() is False
    with pytest.raises(ValueError):
        svc.set_notify_admin_on_ingest("maybe")


def test_put_normalizes_and_ignores_invalid():
    result = update_settings({"notify_admin_on_ingest": "true"}, user="tester")
    assert result["notify_admin_on_ingest"] is True

    result = update_settings({"notify_admin_on_ingest": "maybe"}, user="tester")
    assert result["notify_admin_on_ingest"] is True

    result = update_settings({"notify_admin_on_ingest": "0"}, user="tester")
    assert result["notify_admin_on_ingest"] is False


def test_enabled_sends_once(monkeypatch):
    svc = get_settings_service()
    svc.set_notify_admin_on_ingest(True)
    svc.set_admin_tg_id(555)
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    full = _make_full()
    asyncio.run(bot_ingest._notify_admin_message(full, 2))
    asyncio.run(bot_ingest._notify_admin_message(full, 2))

    assert len(bot.calls) == 1
    chat_id, text = bot.calls[0]
    assert chat_id == 555
    assert "新消息已归档" in text
    assert "channel:News" in text
    assert "Alice" in text
    assert "hello world" in text
    assert "媒体: 2" in text
    assert "https://t.me/news/10" in text


def test_disabled_does_not_send(monkeypatch):
    svc = get_settings_service()
    svc.set_notify_admin_on_ingest(False)
    svc.set_admin_tg_id(555)
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    asyncio.run(bot_ingest._notify_admin_message(_make_full(), 1))
    assert bot.calls == []


def test_missing_admin_does_not_send(monkeypatch):
    svc = get_settings_service()
    svc.set_notify_admin_on_ingest(True)
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    asyncio.run(bot_ingest._notify_admin_message(_make_full(), 1))
    assert bot.calls == []


def test_send_failure_is_swallowed(monkeypatch):
    svc = get_settings_service()
    svc.set_notify_admin_on_ingest(True)
    svc.set_admin_tg_id(555)
    bot = FakeBot(fail=True)
    _patch_bot(monkeypatch, bot)

    asyncio.run(bot_ingest._notify_admin_message(_make_full(), 1))
    assert len(bot.calls) == 1


def test_ingest_notifies_single_but_not_edit(monkeypatch):
    svc = get_settings_service()
    svc.set_access_mode("open")
    svc.set_notify_admin_on_ingest(True)
    svc.set_admin_tg_id(555)
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    assert asyncio.run(bot_ingest.process_message(_base_message(message_id=1)))["decision"] == "allow"
    assert len(bot.calls) == 1

    edited = _base_message(message_id=1, text="hi edited")
    assert asyncio.run(bot_ingest.process_edit(edited))["decision"] == "edited"
    assert len(bot.calls) == 1


def test_album_notifies_once(monkeypatch):
    svc = get_settings_service()
    svc.set_access_mode("open")
    svc.set_notify_admin_on_ingest(True)
    svc.set_admin_tg_id(555)
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    first = _base_message(message_id=1, media_group_id="g1", text=None, photo=_photo("f1", "u1"))
    second = _base_message(
        message_id=2, media_group_id="g1", text=None, caption="cap",
        photo=_photo("f2", "u2"),
    )
    result = asyncio.run(bot_ingest.process_media_group([first, second]))

    assert result["media"] == 2
    assert len(bot.calls) == 1


def test_notification_language_en(monkeypatch):
    svc = get_settings_service()
    svc.set_notify_admin_on_ingest(True)
    svc.set_admin_tg_id(555)
    svc.set_plain("language", "en")
    bot = FakeBot()
    _patch_bot(monkeypatch, bot)

    asyncio.run(bot_ingest._notify_admin_message(_make_full(), 1))
    text = bot.calls[0][1]
    assert text.startswith("New message archived")
    assert "Media: 1" in text
