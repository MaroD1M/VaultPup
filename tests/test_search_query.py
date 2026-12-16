"""R8.1 搜索语法：引号、组合、非法降级、名称解析与 API 集成。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import org_repo, repository, search
from vaultpup.db.session import get_engine
from vaultpup.dto import MediaRef, MessageData
from vaultpup.search_query import (
    parse_query,
    resolve_chat_id,
    resolve_folder_id,
    resolve_tag_id,
)
from vaultpup.web import search_routes
from vaultpup.web.auth import require_user


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(search_routes.router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _add(
    account_id: int,
    tg_message_id: int,
    *,
    text: str | None = None,
    caption: str | None = None,
    content_type: str = "text",
    tg_chat_id: int = 1,
    chat_title: str | None = None,
    chat_username: str | None = None,
    sender_name: str | None = None,
    date: datetime | None = None,
    media: list[MediaRef] | None = None,
) -> int:
    return repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=tg_chat_id,
            tg_message_id=tg_message_id,
            content_type=content_type,  # type: ignore[arg-type]
            text=text,
            caption=caption,
            sender_name=sender_name,
            date=date or datetime(2024, 1, 1, tzinfo=timezone.utc),
            media=media or [],
            chat_title=chat_title,
            chat_username=chat_username,
        )
    )


def _seed() -> tuple[int, int, int]:
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    first = _add(
        account,
        1,
        text="alpha report hello world",
        sender_name="Alice Smith",
        date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        tg_chat_id=-1001,
        chat_title="Aurora News",
        chat_username="aurora",
    )
    second = _add(
        account,
        2,
        caption="alpha report photo",
        content_type="photo",
        sender_name="Bob",
        date=datetime(2024, 1, 2, tzinfo=timezone.utc),
        tg_chat_id=-1002,
        chat_title="Beta Channel",
        chat_username="beta",
        media=[MediaRef(kind="photo", file_id="f2", file_unique_id="u2")],
    )
    third = _add(
        account,
        3,
        text="beta report document",
        content_type="document",
        sender_name="Alice Smith",
        date=datetime(2024, 1, 3, tzinfo=timezone.utc),
        tg_chat_id=-1001,
        chat_title="Aurora News",
        chat_username="aurora",
    )
    org_repo.create_tag("设计")
    org_repo.set_message_tags(first, ["设计"])
    folder = org_repo.create_folder("归档")
    org_repo.add_messages_to_folder(folder["id"], [first])
    return first, second, third


def test_parse_quoted_values_and_combined_operators():
    parsed = parse_query(
        'from:"Alice Smith" type:PHOTO has:media before:2024-02-03 '
        'after:2024-01-01 tag:\'工作 标签\' folder:归档 chat:@news "hello world"'
    )

    assert parsed.sender == "Alice Smith"
    assert parsed.content_type == "photo"
    assert parsed.has_media is True
    assert parsed.before.isoformat() == "2024-02-03"
    assert parsed.after.isoformat() == "2024-01-01"
    assert parsed.tag == "工作 标签"
    assert parsed.folder == "归档"
    assert parsed.chat == "@news"
    assert parsed.text == "hello world"
    assert parsed.warnings == []
    assert parsed.has_filters is True

    quoted_operator = parse_query('"from:Alice" report')
    assert quoted_operator.sender is None
    assert quoted_operator.text == "from:Alice report"


def test_quoted_operator_like_text_is_not_parsed_as_filter():
    parsed = parse_query('"tag:设计" "has:media"')
    assert parsed.tag is None
    assert parsed.has_media is None
    assert parsed.text == "tag:设计 has:media"


def test_invalid_syntax_falls_back_to_free_text_without_crashing():
    parsed = parse_query('before:not-a-date type:bogus has:file from: "quoted free"')

    assert parsed.before is None
    assert parsed.after is None
    assert parsed.content_type is None
    assert parsed.has_media is None
    assert parsed.sender is None
    assert "before:not-a-date" in parsed.text
    assert "type:bogus" in parsed.text
    assert "has:file" in parsed.text
    assert "from:" in parsed.text
    assert "quoted free" in parsed.text
    assert parsed.warnings

    unterminated = parse_query('from:"Alice')
    assert unterminated.sender == "Alice"
    assert "unterminated quote" in unterminated.warnings


def test_name_resolution_by_id_and_name():
    account = repository.ensure_account("bot", 0)
    _add(
        account,
        1,
        text="chat seed",
        tg_chat_id=-2001,
        chat_title="Aurora News",
        chat_username="aurora",
    )
    tag = org_repo.create_tag("设计")
    folder = org_repo.create_folder("归档")

    assert resolve_tag_id("设计") == tag["id"]
    assert resolve_tag_id(str(tag["id"])) == tag["id"]
    assert resolve_folder_id("归档") == folder["id"]
    assert resolve_folder_id(str(folder["id"])) == folder["id"]
    assert resolve_chat_id("-2001") == -2001
    assert resolve_chat_id("aurora") == -2001
    assert resolve_chat_id("@aurora") == -2001
    assert resolve_chat_id("Aurora News") == -2001
    assert resolve_tag_id("missing") is None
    assert resolve_folder_id("missing") is None
    assert resolve_chat_id("missing") is None


def test_search_api_operator_combinations_and_quoted_text():
    first, second, third = _seed()
    client = _client()

    def ids(q: str, **params: object) -> list[int]:
        response = client.get("/api/search", params={"q": q, **params})
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    assert ids('report from:"Alice Smith"') == [third, first]
    assert ids("report type:text") == [first]
    assert ids("report type:photo") == [second]
    assert ids("report has:media") == [second]
    assert ids("report tag:设计") == [first]
    assert ids("report folder:归档") == [first]
    assert ids("report chat:aurora") == [third, first]
    assert ids("report chat:beta") == [second]
    assert ids('report chat:"Aurora News"') == [third, first]
    assert ids("report before:2024-01-02") == [first]
    assert ids("report after:2024-01-02") == [third, second]
    assert ids("report after:2024-01-02 before:2024-01-03") == [second]
    assert ids('"hello world"') == [first]


def test_search_api_filter_only_queries():
    first, second, third = _seed()
    client = _client()

    def ids(q: str, **params: object) -> list[int]:
        response = client.get("/api/search", params={"q": q, **params})
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    assert ids("type:photo") == [second]
    assert ids("type:text") == [first]
    assert ids("tag:设计") == [first]
    assert ids("folder:归档") == [first]
    assert ids("chat:aurora") == [third, first]
    assert ids("has:media") == [second]
    assert ids("before:2024-01-02") == [first]
    assert ids("after:2024-01-02") == [third, second]
    assert ids("type:text before:2024-01-03") == [first]


def test_explicit_query_params_take_precedence():
    first, second, third = _seed()
    client = _client()

    def ids(q: str, **params: object) -> list[int]:
        response = client.get("/api/search", params={"q": q, **params})
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    assert ids("type:photo", type="text") == [first]
    assert ids('report from:"Alice Smith"', sender="Bob") == [second]
    assert ids("chat:aurora", chat_id=-1002) == [second]
    assert ids("before:2024-01-02", date_to="2024-01-03") == [third, second, first]
    assert ids("has:media", has_media="false") == [third, first]


def test_search_api_invalid_and_unknown_values_do_not_crash():
    _seed()
    client = _client()

    for query in (
        "before:not-a-date",
        "type:bogus",
        "has:file",
        "tag:missing",
        "folder:missing",
        "chat:missing",
        'from:"unterminated',
    ):
        response = client.get("/api/search", params={"q": query})
        assert response.status_code == 200, query
        assert response.json()["items"] == [], query
        assert response.json()["warnings"], query

    valid = client.get("/api/search", params={"q": "report type:text"})
    assert valid.status_code == 200
    assert valid.json()["warnings"] == []
