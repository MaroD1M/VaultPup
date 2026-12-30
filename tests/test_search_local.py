"""搜索 API 与本地会话合并检索：范围、排序、分页、过滤与软删除。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.db import repository, search
from vaultpup.db.models import (
    LocalThread,
    LocalThreadAttachment,
    LocalThreadMessage,
)
from vaultpup.db.session import get_engine, session_scope
from vaultpup.dto import MessageData
from vaultpup.web import search_routes
from vaultpup.web.auth import require_user


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(search_routes.router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


def _source_message(tg_id: int, text: str, date: datetime) -> int:
    account = repository.ensure_account("bot", 0)
    return repository.upsert_message(
        MessageData(
            account_id=account,
            source="forward",
            tg_chat_id=1,
            tg_message_id=tg_id,
            content_type="text",
            text=text,
            date=date,
        )
    )


def _local_message(
    thread_id: int,
    text: str,
    created_at: datetime,
    *,
    author: str | None = "tester",
    origin: str = "local",
    is_deleted: bool = False,
    attachment: tuple[str, str, int] | None = None,
) -> int:
    with session_scope() as db:
        message = LocalThreadMessage(
            thread_id=thread_id,
            author=author,
            origin=origin,
            text=text,
            created_at=created_at,
            updated_at=created_at,
            is_deleted=is_deleted,
            deleted_at=created_at if is_deleted else None,
        )
        if attachment is not None:
            name, mime, size = attachment
            message.attachments = [
                LocalThreadAttachment(
                    file_name=name,
                    mime=mime,
                    size_bytes=size,
                    storage_path=f"/tmp/{name}",
                )
            ]
        db.add(message)
        db.flush()
        return message.id


def _thread(title: str, *, is_deleted: bool = False) -> int:
    with session_scope() as db:
        row = LocalThread(
            title=title,
            is_deleted=is_deleted,
            deleted_at=datetime(2024, 3, 5, tzinfo=timezone.utc) if is_deleted else None,
        )
        db.add(row)
        db.flush()
        return row.id


def test_search_scope_all_merges_source_and_local_by_date():
    search.ensure_index(get_engine())
    source_id = _source_message(1, "shared needle source", datetime(2024, 3, 1, tzinfo=timezone.utc))
    thread_id = _thread("本地笔记")
    local_old = _local_message(thread_id, "shared needle local old", datetime(2024, 3, 2, tzinfo=timezone.utc))
    local_new = _local_message(thread_id, "shared needle local new", datetime(2024, 3, 3, tzinfo=timezone.utc))
    client = _client()

    all_result = client.get("/api/search", params={"q": "shared needle", "scope": "all"}).json()
    assert [item["id"] for item in all_result["items"]] == [local_new, local_old, source_id]
    assert [item.get("kind", "message") for item in all_result["items"]] == [
        "local_message",
        "local_message",
        "message",
    ]
    local_item = all_result["items"][0]
    assert local_item["thread_id"] == thread_id
    assert local_item["thread_title"] == "本地笔记"
    assert local_item["author"] == "tester"

    source_only = client.get("/api/search", params={"q": "shared needle", "scope": "source"}).json()
    assert [item["id"] for item in source_only["items"]] == [source_id]
    assert all(item.get("kind") is None for item in source_only["items"])

    local_only = client.get("/api/search", params={"q": "shared needle", "scope": "local"}).json()
    assert [item["id"] for item in local_only["items"]] == [local_new, local_old]
    assert local_only["next_offset"] is None


def test_search_scope_all_pagination_and_bad_scope():
    search.ensure_index(get_engine())
    source_id = _source_message(1, "paged needle source", datetime(2024, 3, 1, tzinfo=timezone.utc))
    thread_id = _thread("分页")
    local_old = _local_message(thread_id, "paged needle local old", datetime(2024, 3, 2, tzinfo=timezone.utc))
    local_new = _local_message(thread_id, "paged needle local new", datetime(2024, 3, 3, tzinfo=timezone.utc))
    client = _client()

    first = client.get("/api/search", params={"q": "paged needle", "scope": "all", "limit": 2}).json()
    assert [item["id"] for item in first["items"]] == [local_new, local_old]
    assert first["next_offset"] == 2

    second = client.get(
        "/api/search",
        params={"q": "paged needle", "scope": "all", "limit": 2, "offset": first["next_offset"]},
    ).json()
    assert [item["id"] for item in second["items"]] == [source_id]
    assert second["next_offset"] is None

    assert client.get("/api/search", params={"q": "x", "scope": "bad"}).status_code == 400


def test_search_local_filters_and_soft_delete():
    search.ensure_index(get_engine())
    thread_id = _thread("筛选")
    photo = _local_message(
        thread_id,
        "filter local photo",
        datetime(2024, 4, 2, tzinfo=timezone.utc),
        author="Guest A",
        origin="collection",
        attachment=("pic.png", "image/png", 10),
    )
    text = _local_message(
        thread_id,
        "filter local text",
        datetime(2024, 4, 3, tzinfo=timezone.utc),
        author="Alice",
    )
    deleted = _local_message(
        thread_id,
        "filter local deleted",
        datetime(2024, 4, 4, tzinfo=timezone.utc),
        is_deleted=True,
    )
    hidden_thread = _thread("隐藏", is_deleted=True)
    hidden = _local_message(
        hidden_thread,
        "filter local hidden thread",
        datetime(2024, 4, 5, tzinfo=timezone.utc),
    )
    client = _client()

    local = client.get("/api/search", params={"q": "filter local", "scope": "local"}).json()
    assert {item["id"] for item in local["items"]} == {photo, text}
    assert deleted not in {item["id"] for item in local["items"]}
    assert hidden not in {item["id"] for item in local["items"]}

    by_photo = client.get(
        "/api/search", params={"q": "filter local", "scope": "local", "type": "photo"}
    ).json()
    assert [item["id"] for item in by_photo["items"]] == [photo]
    assert by_photo["items"][0]["attachment_count"] == 1

    by_sender = client.get(
        "/api/search", params={"q": "filter local", "scope": "local", "sender": "Guest"}
    ).json()
    assert [item["id"] for item in by_sender["items"]] == [photo]

    with_media = client.get(
        "/api/search", params={"q": "filter local", "scope": "local", "has_media": "true"}
    ).json()
    assert [item["id"] for item in with_media["items"]] == [photo]
    without_media = client.get(
        "/api/search", params={"q": "filter local", "scope": "local", "has_media": "false"}
    ).json()
    assert [item["id"] for item in without_media["items"]] == [text]

    by_date = client.get(
        "/api/search",
        params={"q": "filter local", "scope": "local", "date_from": "2024-04-03"},
    ).json()
    assert [item["id"] for item in by_date["items"]] == [text]

    warned = client.get(
        "/api/search", params={"q": "filter local tag:foo", "scope": "local"}
    ).json()
    assert any("tag filter only applies" in warning for warning in warned["warnings"])


def test_search_local_falls_back_to_like_without_fts(monkeypatch):
    monkeypatch.setattr(search, "_detect_fts5_trigram", lambda engine: False)
    thread_id = _thread("回退")
    local_id = _local_message(
        thread_id,
        "fallback local needle",
        datetime(2024, 5, 1, tzinfo=timezone.utc),
    )
    client = _client()
    result = client.get("/api/search", params={"q": "needle", "scope": "local"}).json()
    assert [item["id"] for item in result["items"]] == [local_id]


def test_search_all_scope_source_only_filters_exclude_local():
    from vaultpup.db import org_repo

    search.ensure_index(get_engine())
    source_id = _source_message(1, "scope filter needle source", datetime(2024, 6, 1, tzinfo=timezone.utc))
    tag = org_repo.create_tag("范围")
    org_repo.set_message_tags(source_id, ["范围"])
    thread_id = _thread("范围本地")
    _local_message(thread_id, "scope filter needle local", datetime(2024, 6, 2, tzinfo=timezone.utc))
    client = _client()

    unfiltered = client.get(
        "/api/search", params={"q": "scope filter needle", "scope": "all"}
    ).json()
    assert len(unfiltered["items"]) == 2

    filtered = client.get(
        "/api/search",
        params={"q": "scope filter needle", "scope": "all", "tag_id": tag["id"]},
    ).json()
    assert [item["id"] for item in filtered["items"]] == [source_id]
    assert filtered["items"][0].get("kind") is None


def test_search_local_finds_attachment_filename_and_primary_author_alias():
    from vaultpup.db import users
    from vaultpup.web.auth import hash_password

    search.ensure_index(get_engine())
    users.upsert_admin("admin", hash_password("password123"))
    user = users.get_primary()
    assert user is not None
    users.update_profile(user.id, username="admin", display_name="档案管理员")
    thread_id = _thread("文件名")
    local_id = _local_message(
        thread_id,
        "正文不包含目标词",
        datetime(2024, 7, 1, tzinfo=timezone.utc),
        author="admin",
        attachment=("年度报告.pdf", "application/pdf", 20),
    )
    client = _client()

    by_filename = client.get(
        "/api/search", params={"q": "年度报告", "scope": "local"}
    ).json()
    assert [item["id"] for item in by_filename["items"]] == [local_id]

    by_display = client.get(
        "/api/search", params={"q": "正文", "scope": "local", "sender": "档案管理员"}
    ).json()
    assert [item["id"] for item in by_display["items"]] == [local_id]

    monkeypatch = __import__("pytest").MonkeyPatch()
    monkeypatch.setattr(search, "_detect_fts5_trigram", lambda engine: False)
    try:
        by_filename_like = client.get(
            "/api/search", params={"q": "年度报告", "scope": "local"}
        ).json()
        assert [item["id"] for item in by_filename_like["items"]] == [local_id]
    finally:
        monkeypatch.undo()
