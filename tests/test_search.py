"""全文搜索：FTS5 子串/编辑/删除、LIKE 回退与 API 形状。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete

from vaultpup.db import repository, search
from vaultpup.db.models import Message
from vaultpup.db.session import get_engine, session_scope
from vaultpup.dto import MediaRef, MessageData


def _add(
    account_id: int,
    tg_message_id: int,
    *,
    text: str | None = None,
    caption: str | None = None,
    date: datetime | None = None,
    media: list[MediaRef] | None = None,
    sender_name: str | None = None,
) -> int:
    return repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=1,
            tg_message_id=tg_message_id,
            content_type="text" if text else "photo",
            text=text,
            caption=caption,
            sender_name=sender_name,
            date=date or datetime(2024, 1, 1, tzinfo=timezone.utc),
            media=media or [],
        )
    )


def test_fts_substring_chinese_and_english():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    cn = _add(account, 1, text="今天你好世界欢迎")
    en = _add(account, 2, text="Hello World archive")

    assert search.search_messages("你好世") == [cn]
    assert search.search_messages("ello") == [en]


def test_fts_backfills_rows_inserted_before_index():
    account = repository.ensure_account("bot", 0)
    msg_id = _add(account, 1, text="legacy existing row")

    search.ensure_index(get_engine())

    assert search.search_messages("existing") == [msg_id]


def test_fts_edit_updates_index():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    msg_id = _add(account, 1, text="obsolete keyword")

    assert search.search_messages("obsolete") == [msg_id]

    repository.update_message_content(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=1,
            content_type="text",
            text="freshtoken replacement",
            edit_date=datetime(2024, 1, 2, tzinfo=timezone.utc),
        )
    )

    assert search.search_messages("obsolete") == []
    assert search.search_messages("freshtoken") == [msg_id]


def test_fts_delete_removes_from_index():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    msg_id = _add(account, 1, text="removable target")

    assert search.search_messages("removable") == [msg_id]

    with session_scope() as db:
        db.execute(delete(Message).where(Message.id == msg_id))

    assert search.search_messages("removable") == []


def test_empty_query_returns_empty():
    search.ensure_index(get_engine())
    assert search.search_messages("") == []
    assert search.search_messages("   ") == []


def test_limit_and_date_desc_order():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    first = _add(account, 1, text="needle one", date=datetime(2024, 1, 1, tzinfo=timezone.utc))
    second = _add(account, 2, text="needle two", date=datetime(2024, 1, 2, tzinfo=timezone.utc))
    third = _add(account, 3, text="needle three", date=datetime(2024, 1, 3, tzinfo=timezone.utc))

    assert search.search_messages("needle") == [third, second, first]
    assert search.search_messages("needle", limit=2) == [third, second]


def test_like_fallback_and_wildcard_escaping(monkeypatch):
    search.ensure_index(get_engine())
    monkeypatch.setattr(search, "_should_use_fts", lambda engine, query: False)

    account = repository.ensure_account("bot", 0)
    pct = _add(account, 1, text="a%c pie")
    und = _add(account, 2, text="a_c pie")
    plain = _add(account, 3, text="abc pie")

    assert search.search_messages("a%c") == [pct]
    assert search.search_messages("a_c") == [und]
    assert search.search_messages("abc") == [plain]


def test_search_api_shape_and_auth_override():
    from vaultpup.web import search_routes
    from vaultpup.web.auth import require_user

    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    msg_id = _add(
        account,
        1,
        caption="api searchable caption",
        media=[MediaRef(kind="photo", file_id="f1", file_unique_id="u1")],
    )
    second = _add(account, 2, caption="api searchable second")

    app = FastAPI()
    app.include_router(search_routes.router)
    app.dependency_overrides[require_user] = lambda: "tester"
    client = TestClient(app)

    response = client.get("/api/search", params={"q": "searchable"})
    assert response.status_code == 200
    data = response.json()
    assert data["query"] == "searchable"
    assert [item["id"] for item in data["items"]] == [second, msg_id]
    by_id = {item["id"]: item for item in data["items"]}
    assert by_id[msg_id]["caption"] == "api searchable caption"
    assert by_id[msg_id]["media"][0]["kind"] == "photo"

    limited = client.get("/api/search", params={"q": "searchable", "limit": 1})
    assert [item["id"] for item in limited.json()["items"]] == [second]

    empty = client.get("/api/search", params={"q": ""})
    assert empty.json() == {
        "items": [],
        "query": "",
        "next_offset": None,
        "warnings": [],
    }


def _add_typed(
    account_id: int,
    tg_message_id: int,
    *,
    text: str | None = None,
    caption: str | None = None,
    content_type: str = "text",
    tg_chat_id: int = 1,
    date: datetime | None = None,
) -> int:
    return repository.upsert_message(
        MessageData(
            account_id=account_id,
            source="forward",
            tg_chat_id=tg_chat_id,
            tg_message_id=tg_message_id,
            content_type=content_type,
            text=text,
            caption=caption,
            date=date or datetime(2024, 1, 1, tzinfo=timezone.utc),
            media=[],
        )
    )


def _search_client() -> TestClient:
    from vaultpup.web import search_routes
    from vaultpup.web.auth import require_user

    app = FastAPI()
    app.include_router(search_routes.router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def test_search_filters_date_sender_media_tag_folder():
    from vaultpup.db import org_repo

    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    first = _add(
        account,
        1,
        text="filter target one",
        date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        sender_name="Alice",
        media=[MediaRef(kind="photo", file_id="f1")],
    )
    second = _add(
        account,
        2,
        text="filter target two",
        date=datetime(2024, 1, 2, tzinfo=timezone.utc),
        sender_name="Bob",
    )
    tag = org_repo.create_tag("搜索标签")
    org_repo.set_message_tags(first, ["搜索标签"])
    folder = org_repo.create_folder("搜索文件夹")
    org_repo.add_messages_to_folder(folder["id"], [first])
    client = _search_client()

    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "sender": "Alice"}).json()["items"]] == [first]
    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "date_from": "2024-01-02"}).json()["items"]] == [second]
    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "date_to": "2024-01-01"}).json()["items"]] == [first]
    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "has_media": "true"}).json()["items"]] == [first]
    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "tag_id": tag["id"]}).json()["items"]] == [first]
    assert [x["id"] for x in client.get("/api/search", params={"q": "filter target", "folder_id": folder["id"]}).json()["items"]] == [first]


def test_search_messages_offset_pagination():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    ids = [
        _add(
            account,
            i,
            text=f"paged needle {i}",
            date=datetime(2024, 1, i, tzinfo=timezone.utc),
        )
        for i in range(1, 6)
    ]
    newest_first = list(reversed(ids))

    assert search.search_messages("needle", limit=2, offset=0) == newest_first[:2]
    assert search.search_messages("needle", limit=2, offset=2) == newest_first[2:4]
    assert search.search_messages("needle", limit=2, offset=4) == newest_first[4:]
    assert search.search_messages("needle", limit=2, offset=9) == []


def test_search_api_pagination_and_next_offset_semantics():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    ids = [
        _add(
            account,
            i,
            text=f"next offset needle {i}",
            date=datetime(2024, 2, i, tzinfo=timezone.utc),
        )
        for i in range(1, 6)
    ]
    newest_first = list(reversed(ids))
    client = _search_client()

    first = client.get("/api/search", params={"q": "needle", "limit": 2}).json()
    assert [item["id"] for item in first["items"]] == newest_first[:2]
    assert first["query"] == "needle"
    assert first["next_offset"] == 2

    second = client.get(
        "/api/search", params={"q": "needle", "limit": 2, "offset": first["next_offset"]}
    ).json()
    assert [item["id"] for item in second["items"]] == newest_first[2:4]
    assert second["next_offset"] == 4

    third = client.get(
        "/api/search", params={"q": "needle", "limit": 2, "offset": second["next_offset"]}
    ).json()
    assert [item["id"] for item in third["items"]] == newest_first[4:]
    assert third["next_offset"] is None

    beyond = client.get(
        "/api/search", params={"q": "needle", "limit": 2, "offset": 50}
    ).json()
    assert beyond["items"] == []
    assert beyond["next_offset"] is None

    exact = client.get("/api/search", params={"q": "needle", "limit": 5}).json()
    assert len(exact["items"]) == 5
    assert exact["next_offset"] is None

    clamped_low = client.get("/api/search", params={"q": "needle", "limit": 0}).json()
    assert len(clamped_low["items"]) == 1
    clamped_high = client.get("/api/search", params={"q": "needle", "limit": 999}).json()
    assert len(clamped_high["items"]) == 5
    assert clamped_high["next_offset"] is None


def test_search_api_type_and_chat_filters():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    text_chat1 = _add_typed(
        account, 1, text="filter needle text", content_type="text", tg_chat_id=1
    )
    photo_chat1 = _add_typed(
        account, 2, caption="filter needle photo", content_type="photo", tg_chat_id=1
    )
    photo_chat2 = _add_typed(
        account, 3, caption="filter needle other", content_type="photo", tg_chat_id=2
    )
    video_chat2 = _add_typed(
        account, 4, caption="filter needle video", content_type="video", tg_chat_id=2
    )
    client = _search_client()

    all_items = client.get("/api/search", params={"q": "needle"}).json()["items"]
    assert {item["id"] for item in all_items} == {
        text_chat1,
        photo_chat1,
        photo_chat2,
        video_chat2,
    }

    photos = client.get("/api/search", params={"q": "needle", "type": "photo"}).json()
    assert {item["id"] for item in photos["items"]} == {photo_chat1, photo_chat2}
    assert photos["next_offset"] is None

    chat2 = client.get("/api/search", params={"q": "needle", "chat_id": 2}).json()
    assert {item["id"] for item in chat2["items"]} == {photo_chat2, video_chat2}

    combined = client.get(
        "/api/search", params={"q": "needle", "type": "photo", "chat_id": 1}
    ).json()
    assert [item["id"] for item in combined["items"]] == [photo_chat1]

    none = client.get("/api/search", params={"q": "needle", "type": "audio"}).json()
    assert none["items"] == []


def test_search_filters_work_in_like_fallback(monkeypatch):
    search.ensure_index(get_engine())
    monkeypatch.setattr(search, "_should_use_fts", lambda engine, query: False)
    account = repository.ensure_account("bot", 0)
    text_chat1 = _add_typed(
        account, 1, text="fallback needle text", content_type="text", tg_chat_id=1
    )
    photo_chat2 = _add_typed(
        account, 2, caption="fallback needle photo", content_type="photo", tg_chat_id=2
    )

    assert search.search_messages(
        "needle", content_type="photo", chat_id=2
    ) == [photo_chat2]
    assert search.search_messages("needle", content_type="text") == [text_chat1]
    assert search.search_messages("needle", chat_id=2) == [photo_chat2]
    assert search.search_messages("needle", chat_id=3) == []


def test_search_api_chinese_english_with_pagination():
    search.ensure_index(get_engine())
    account = repository.ensure_account("bot", 0)
    cn = _add(
        account,
        1,
        text="中文分页关键词",
        date=datetime(2024, 3, 1, tzinfo=timezone.utc),
    )
    en = _add(
        account,
        2,
        text="english pagination keyword",
        date=datetime(2024, 3, 2, tzinfo=timezone.utc),
    )
    client = _search_client()

    cn_result = client.get("/api/search", params={"q": "分页", "limit": 1}).json()
    assert [item["id"] for item in cn_result["items"]] == [cn]
    assert cn_result["next_offset"] is None

    en_result = client.get("/api/search", params={"q": "pagination", "limit": 1}).json()
    assert [item["id"] for item in en_result["items"]] == [en]
    assert en_result["next_offset"] is None
