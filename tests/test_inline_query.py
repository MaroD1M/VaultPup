from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from vaultpup.db import repository, search
from vaultpup.dto import MediaRef, MessageData
from vaultpup.ingest import inline
from vaultpup.settings.service import get_settings_service


def _add(
    tg_message_id: int,
    *,
    text: str | None = None,
    caption: str | None = None,
    content_type: str = "text",
    forward_name: str | None = "News",
    sender_name: str | None = "Alice",
    date: datetime | None = None,
    media: list[MediaRef] | None = None,
) -> int:
    account = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=-1001,
            tg_message_id=tg_message_id,
            forward_kind="channel",
            forward_name=forward_name,
            sender_name=sender_name,
            content_type=content_type,
            text=text,
            caption=caption,
            date=date or datetime(2024, 5, 6, 7, 8, tzinfo=timezone.utc),
            media=media or [],
        )
    )


class FakeInlineQuery:
    def __init__(self, user_id: int | None, query: str = "") -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.query = query
        self.calls: list[tuple[list, dict]] = []

    async def answer(self, results, **kwargs):
        self.calls.append((results, kwargs))
        return None


def _run(query: FakeInlineQuery) -> None:
    asyncio.run(inline.handle_inline_query(query))


def test_admin_receives_results_and_non_admin_gets_empty(monkeypatch):
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    _add(1, text="needle admin result")

    admin = FakeInlineQuery(7, "needle")
    _run(admin)
    assert admin.calls
    results, kwargs = admin.calls[0]
    assert results
    assert kwargs["is_personal"] is True
    assert kwargs["cache_time"] == 0

    def _boom(*_args, **_kwargs):
        raise AssertionError("search must not run for non-admin")

    monkeypatch.setattr(inline, "results_for", _boom)
    stranger = FakeInlineQuery(8, "needle")
    _run(stranger)
    assert stranger.calls[0][0] == []


def test_empty_query_returns_empty_results():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    _add(1, text="needle empty")

    assert inline.results_for("") == []
    assert inline.results_for("   ") == []

    query = FakeInlineQuery(7, "   ")
    _run(query)
    assert query.calls[0][0] == []


def test_search_results_include_source_description_and_deep_link():
    svc = get_settings_service()
    svc.set_public_base_url("https://vault.example.com")
    message_id = _add(
        1,
        text="needle full story",
        content_type="photo",
        media=[
            MediaRef(kind="photo", file_id="f1", file_unique_id="u1"),
            MediaRef(kind="photo", file_id="f2", file_unique_id="u2"),
        ],
    )

    results = inline.results_for("needle", lang="en")
    assert len(results) == 1
    article = results[0]
    assert article.id == f"m{message_id}"
    assert "News" in article.title
    assert "needle" in article.title
    assert "2024" in article.description
    assert "photo" in article.description
    assert "Media 2" in article.description

    content = article.input_message_content
    assert content.parse_mode == "HTML"
    assert f"https://vault.example.com/m/{message_id}" in content.message_text
    assert "needle full story" in content.message_text

    svc.set_public_base_url("")
    no_link = inline.results_for("needle", lang="en")[0]
    assert "/m/" not in no_link.input_message_content.message_text
    assert no_link.id == article.id


def test_long_content_is_truncated_and_escaped():
    _add(
        1,
        text="token <b>" + "<" * 5000,
        forward_name="Source " + "y" * 200,
    )

    results = inline.results_for("token", lang="zh")
    assert len(results) == 1
    article = results[0]
    assert len(article.title) <= inline.TITLE_LIMIT
    assert len(article.description) <= inline.DESCRIPTION_LIMIT
    assert len(article.input_message_content.message_text) <= inline.TEXT_LIMIT
    assert "…" in article.title
    assert "…" in article.input_message_content.message_text
    assert "&lt;b&gt;" in article.input_message_content.message_text


def test_limit_and_search_exception(monkeypatch):
    for index in range(15):
        _add(index + 1, text=f"needle item {index}")

    results = inline.results_for("needle")
    assert len(results) == inline.INLINE_LIMIT
    assert len({item.id for item in results}) == inline.INLINE_LIMIT

    def _fail(*_args, **_kwargs):
        raise RuntimeError("search exploded")

    monkeypatch.setattr(search, "search_messages", _fail)
    assert inline.results_for("needle") == []


def test_inline_answer_failure_is_swallowed(monkeypatch):
    svc = get_settings_service()
    svc.set_admin_tg_id(7)

    class BrokenQuery(FakeInlineQuery):
        async def answer(self, results, **kwargs):
            raise RuntimeError("telegram down")

    _run(BrokenQuery(7, "needle"))
