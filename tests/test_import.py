"""数据库导入：JSON / 包往返、幂等、媒体去重、zip 安全与坏输入。"""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from vaultpup import main as cli_main
from vaultpup.config import get_settings
from vaultpup.db.models import (
    Account,
    Favorite,
    Folder,
    Media,
    Message,
    MessageFolder,
    MessageTag,
    Note,
    Tag,
)
from vaultpup.db.session import session_scope
from vaultpup.export.exporter import export_json, export_package
from vaultpup.export.importer import ImportError, import_json, import_package


def _reset_data_dir(monkeypatch, data_dir: Path) -> None:
    monkeypatch.setenv("VAULTPUP_DATA_DIR", str(data_dir))
    get_settings.cache_clear()

    from vaultpup.db import session as session_mod
    from vaultpup.db.models import Base
    from vaultpup.settings import service as service_mod

    service_mod.get_settings_service.cache_clear()
    if session_mod._engine is not None:
        session_mod._engine.dispose()
    session_mod._engine = None
    session_mod._SessionLocal = None
    Base.metadata.create_all(session_mod.get_engine())


def _seed(*, duplicate_media: bool = False, missing_media: bool = False) -> dict[str, object]:
    settings = get_settings()
    blobs = settings.media_dir / "blobs"
    thumbs = settings.media_dir / "thumbs"
    blobs.mkdir(parents=True, exist_ok=True)
    thumbs.mkdir(parents=True, exist_ok=True)

    content = b"photo-bytes-for-import"
    sha = hashlib.sha256(content).hexdigest()
    (blobs / sha).write_bytes(content)
    thumb_bytes = b"thumb-bytes-for-import"
    thumb_path = thumbs / "1.webp"
    thumb_path.write_bytes(thumb_bytes)

    with session_scope() as db:
        account = Account(kind="bot", telegram_id=0, display_name="Bot")
        db.add(account)
        db.flush()

        work = Folder(name="Work")
        db.add(work)
        db.flush()
        photos = Folder(name="Photos", parent_id=work.id)
        db.add(photos)
        db.flush()

        message = Message(
            account_id=account.id,
            tg_chat_id=-1001,
            tg_message_id=10,
            source="forward",
            sender_id=777,
            sender_name="Alice",
            forward_kind="channel",
            forward_name="Source Channel",
            forward_message_id=9,
            message_link="https://t.me/source/9",
            content_type="photo",
            text="hello import",
            caption="caption text",
            entities_json=[{"type": "bold", "offset": 0, "length": 5}],
            caption_entities_json=[{"type": "italic", "offset": 0, "length": 7}],
            date=datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        )
        db.add(message)
        db.flush()

        db.add(
            Media(
                message_id=message.id,
                kind="photo",
                mime="image/jpeg",
                file_name="photo.jpg",
                size_bytes=len(content),
                width=10,
                height=20,
                sha256=sha,
                blob_path=str(blobs / sha),
                thumb_path=str(thumb_path),
                status="ready",
            )
        )

        tag = Tag(name="important", color="#ff0000")
        db.add(tag)
        db.flush()
        db.add(MessageTag(message_id=message.id, tag_id=tag.id))
        db.add(Favorite(message_id=message.id))
        db.add(Note(message_id=message.id, body="备注 <x>"))
        db.add(MessageFolder(message_id=message.id, folder_id=photos.id))

        second = Message(
            account_id=account.id,
            tg_chat_id=-1001,
            tg_message_id=11,
            source="forward",
            content_type="text",
            text="second message",
            date=datetime(2024, 1, 3, 3, 4, 5, tzinfo=timezone.utc),
        )
        db.add(second)
        db.flush()

        if duplicate_media:
            db.add(
                Media(
                    message_id=second.id,
                    kind="photo",
                    mime="image/jpeg",
                    file_name="copy.jpg",
                    size_bytes=len(content),
                    sha256=sha,
                    blob_path=str(blobs / sha),
                    status="ready",
                )
            )
        if missing_media:
            db.add(
                Media(
                    message_id=second.id,
                    kind="video",
                    mime="video/mp4",
                    file_name="missing.mp4",
                    sha256="f" * 64,
                    blob_path=str(settings.data_dir / "missing" / "missing.mp4"),
                    status="ready",
                )
            )

        db.flush()
        return {
            "message_id": message.id,
            "second_id": second.id,
            "sha": sha,
            "thumb_bytes": thumb_bytes,
            "message_count": 2,
        }


def _target_snapshot() -> dict[str, object]:
    with session_scope() as db:
        messages = list(db.scalars(select(Message).order_by(Message.tg_message_id)))
        media = list(db.scalars(select(Media).order_by(Media.id)))
        tags = list(db.scalars(select(Tag).order_by(Tag.name)))
        folders = list(db.scalars(select(Folder).order_by(Folder.name)))
        favorites = list(db.scalars(select(Favorite)))
        notes = list(db.scalars(select(Note)))
        message_tags = list(db.scalars(select(MessageTag)))
        message_folders = list(db.scalars(select(MessageFolder)))
    return {
        "messages": messages,
        "media": media,
        "tags": tags,
        "folders": folders,
        "favorites": favorites,
        "notes": notes,
        "message_tags": message_tags,
        "message_folders": message_folders,
    }


def _assert_extras_restored(snapshot: dict[str, object]) -> None:
    photo = next(m for m in snapshot["messages"] if m.tg_message_id == 10)
    assert photo.source == "forward"
    assert photo.sender_name == "Alice"
    assert photo.forward_kind == "channel"
    assert photo.forward_name == "Source Channel"
    assert photo.text == "hello import"
    assert photo.caption == "caption text"
    assert photo.entities_json == [{"type": "bold", "offset": 0, "length": 5}]
    assert photo.caption_entities_json == [{"type": "italic", "offset": 0, "length": 7}]
    assert photo.date.year == 2024

    assert [tag.name for tag in snapshot["tags"]] == ["important"]
    assert len(snapshot["message_tags"]) == 1
    assert [fav.message_id for fav in snapshot["favorites"]] == [photo.id]
    assert [note.body for note in snapshot["notes"]] == ["备注 <x>"]

    names = {folder.name for folder in snapshot["folders"]}
    assert {"Work", "Photos"} <= names
    work = next(folder for folder in snapshot["folders"] if folder.name == "Work")
    photos = next(folder for folder in snapshot["folders"] if folder.name == "Photos")
    assert photos.parent_id == work.id
    assert [link.folder_id for link in snapshot["message_folders"]] == [photos.id]


def test_import_json_roundtrip_and_idempotent(tmp_path, monkeypatch):
    source_dir = tmp_path / "source"
    _reset_data_dir(monkeypatch, source_dir)
    seed = _seed()
    export_path = tmp_path / "export.json"
    export_json(export_path)

    _reset_data_dir(monkeypatch, tmp_path / "target")
    stats = import_json(export_path)

    assert stats["messages_imported"] == seed["message_count"]
    assert stats["messages_skipped"] == 0
    assert stats["media_imported"] == 1
    assert stats["media_skipped"] == 0
    assert stats["errors"] == []

    snapshot = _target_snapshot()
    _assert_extras_restored(snapshot)
    assert len(snapshot["messages"]) == 2
    media = snapshot["media"][0]
    assert media.status == "failed"
    assert media.error == "imported without media"
    assert media.blob_path is None
    assert media.thumb_path is None
    assert media.sha256 == seed["sha"]

    again = import_json(export_path)
    assert again["messages_imported"] == 0
    assert again["messages_skipped"] == 2
    assert again["media_imported"] == 0
    assert again["media_skipped"] == 1
    assert again["errors"] == []

    after = _target_snapshot()
    assert len(after["messages"]) == 2
    assert len(after["media"]) == 1
    assert len(after["tags"]) == 1
    assert len(after["folders"]) == 2
    assert len(after["favorites"]) == 1
    assert len(after["notes"]) == 1


def test_import_package_restores_media_and_dedups_blob(tmp_path, monkeypatch):
    source_dir = tmp_path / "source"
    _reset_data_dir(monkeypatch, source_dir)
    seed = _seed(duplicate_media=True)
    package = tmp_path / "export.zip"
    export_package(package)

    _reset_data_dir(monkeypatch, tmp_path / "target")
    stats = import_package(package)

    assert stats["messages_imported"] == 2
    assert stats["messages_skipped"] == 0
    assert stats["media_imported"] == 2
    assert stats["media_skipped"] == 0
    assert stats["errors"] == []

    snapshot = _target_snapshot()
    _assert_extras_restored(snapshot)
    assert len(snapshot["media"]) == 2
    paths = set()
    for media in snapshot["media"]:
        assert media.status == "ready"
        assert media.error is None
        assert media.sha256 == seed["sha"]
        assert media.blob_path is not None
        path = Path(media.blob_path)
        assert path.is_file()
        assert path.read_bytes() == b"photo-bytes-for-import"
        paths.add(path)
    assert len(paths) == 1

    blobs = get_settings().media_dir / "blobs"
    assert len([p for p in blobs.iterdir() if p.is_file()]) == 1

    thumbs = [m.thumb_path for m in snapshot["media"] if m.thumb_path]
    assert len(thumbs) == 1
    assert Path(thumbs[0]).read_bytes() == seed["thumb_bytes"]


def test_import_package_missing_media_is_counted(tmp_path, monkeypatch):
    _reset_data_dir(monkeypatch, tmp_path / "source")
    _seed(missing_media=True)
    package = tmp_path / "export.zip"
    export_package(package)

    _reset_data_dir(monkeypatch, tmp_path / "target")
    stats = import_package(package)

    assert stats["messages_imported"] == 2
    assert stats["media_imported"] == 2
    assert stats["media_skipped"] == 1
    snapshot = _target_snapshot()
    failed = [m for m in snapshot["media"] if m.status == "failed"]
    assert len(failed) == 1
    assert failed[0].error == "imported without media"


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"{",
        b"[]",
        json.dumps({"format": "other", "format_version": 1, "messages": []}).encode(),
        json.dumps({"format": "vaultpup-export", "format_version": 2, "messages": []}).encode(),
        json.dumps({"format": "vaultpup-export", "format_version": 1}).encode(),
    ],
)
def test_import_json_rejects_empty_or_bad_payload(tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_bytes(payload)
    with pytest.raises(ImportError):
        import_json(path)


def test_import_json_missing_file(tmp_path):
    with pytest.raises(ImportError):
        import_json(tmp_path / "nope.json")


def test_import_package_rejects_path_traversal(tmp_path):
    payload = {"format": "vaultpup-export", "format_version": 1, "messages": []}
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as archive:
        archive.writestr("export.json", json.dumps(payload))
        archive.writestr("../evil.txt", "pwned")

    with pytest.raises(ImportError, match="路径穿越"):
        import_package(evil)

    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path.parent / "evil.txt").exists()


def test_import_package_rejects_bad_zip_and_missing_export(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ImportError):
        import_package(bad)

    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("readme.txt", "hi")
    with pytest.raises(ImportError, match="export.json"):
        import_package(empty)


def test_import_json_tolerates_bad_message_and_reports_error(tmp_path):
    payload = {
        "format": "vaultpup-export",
        "format_version": 1,
        "messages": [
            {
                "chat": {"tg_chat_id": -2002},
                "tg_message_id": 1,
                "source": "bot",
                "content_type": "text",
                "text": "ok",
            },
            {"tg_message_id": 2, "content_type": "text", "text": "missing chat"},
        ],
    }
    path = tmp_path / "partial.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    stats = import_json(path)

    assert stats["messages_imported"] == 1
    assert stats["messages_skipped"] == 0
    assert len(stats["errors"]) == 1
    assert "message[1]" in stats["errors"][0]
    snapshot = _target_snapshot()
    assert [m.tg_message_id for m in snapshot["messages"]] == [1]


def test_cli_db_import_json_and_errors(tmp_path, monkeypatch, capsys):
    _reset_data_dir(monkeypatch, tmp_path / "source")
    _seed()
    export_path = tmp_path / "export.json"
    export_json(export_path)

    assert cli_main.cli(["db", "import"]) == 2
    assert "计划" in capsys.readouterr().out

    _reset_data_dir(monkeypatch, tmp_path / "target")
    assert cli_main.cli(["db", "import", "--json", str(export_path)]) == 0
    out = capsys.readouterr().out
    assert "messages_imported=2" in out
    assert "errors=0" in out

    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert cli_main.cli(["db", "import", "--json", str(bad)]) == 2
    assert "db import 失败" in capsys.readouterr().err


def test_cli_db_import_package(tmp_path, monkeypatch, capsys):
    _reset_data_dir(monkeypatch, tmp_path / "source")
    _seed()
    package = tmp_path / "export.zip"
    export_package(package)

    _reset_data_dir(monkeypatch, tmp_path / "target")
    assert cli_main.cli(["db", "import", "--package", str(package)]) == 0
    out = capsys.readouterr().out
    assert "imported package" in out
    assert "media_imported=1" in out


def test_cli_db_import_rejects_both_sources(tmp_path, capsys):
    json_path = tmp_path / "a.json"
    package_path = tmp_path / "a.zip"
    assert (
        cli_main.cli(
            ["db", "import", "--json", str(json_path), "--package", str(package_path)]
        )
        == 2
    )
    assert "只能指定一个" in capsys.readouterr().err
