"""整理功能数据访问：标签、文件夹、收藏、备注。

每个函数只使用一个 ``session_scope``，避免 SQLite 下嵌套事务；路由层只调用
一次本模块函数即可保证一次请求内的原子性。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from vaultpup.db.models import (
    Favorite,
    Folder,
    Message,
    MessageFolder,
    MessageTag,
    Note,
    ShareLink,
    Tag,
    utcnow,
)
from vaultpup.db.session import session_scope

_UNSET = object()


def _tag_dict(tag: Tag) -> dict[str, Any]:
    return {"id": tag.id, "name": tag.name, "color": tag.color}


def _folder_dict(folder: Folder, message_count: int | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": folder.id,
        "name": folder.name,
        "parent_id": folder.parent_id,
        "created_at": folder.created_at.isoformat() if folder.created_at else None,
    }
    if message_count is not None:
        data["message_count"] = message_count
    return data


def _clean_name(value: Any, field: str = "name") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须是非空字符串")
    name = value.strip()
    if not name:
        raise ValueError(f"{field} 必须是非空字符串")
    return name


def list_tags() -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.scalars(select(Tag).order_by(Tag.name, Tag.id))
        return [_tag_dict(t) for t in rows]


def create_tag(name: Any, color: Any = None) -> dict[str, Any]:
    name = _clean_name(name)
    if color is not None and not isinstance(color, str):
        raise ValueError("color 必须是字符串")
    color = color.strip() if isinstance(color, str) and color.strip() else None
    with session_scope() as db:
        tag = db.scalar(select(Tag).where(Tag.name == name))
        if tag is None:
            tag = Tag(name=name, color=color)
            db.add(tag)
            db.flush()
        return _tag_dict(tag)


def set_message_tags(message_id: int, names: Any) -> list[dict[str, Any]]:
    if not isinstance(names, list):
        raise ValueError("tags 必须是字符串数组")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = _clean_name(raw, "标签名")
        if name not in seen:
            seen.add(name)
            cleaned.append(name)

    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise LookupError("消息不存在")
        tags: list[Tag] = []
        for name in cleaned:
            tag = db.scalar(select(Tag).where(Tag.name == name))
            if tag is None:
                tag = Tag(name=name)
                db.add(tag)
                db.flush()
            tags.append(tag)
        db.execute(delete(MessageTag).where(MessageTag.message_id == message_id))
        for tag in tags:
            db.add(MessageTag(message_id=message_id, tag_id=tag.id))
        db.flush()
        return [_tag_dict(t) for t in tags]


def get_tag(tag_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        tag = db.get(Tag, tag_id)
        return _tag_dict(tag) if tag is not None else None


def list_messages_by_tag(tag_id: int, limit: int = 50) -> list[Message]:
    with session_scope() as db:
        stmt = (
            select(Message)
            .join(MessageTag, MessageTag.message_id == Message.id)
            .options(selectinload(Message.media))
            .where(MessageTag.tag_id == tag_id, Message.is_deleted.is_(False))
            .order_by(Message.date.desc(), Message.id.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))


def toggle_favorite(message_id: int) -> bool:
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise LookupError("消息不存在")
        favorite = db.get(Favorite, message_id)
        if favorite is not None:
            db.delete(favorite)
            return False
        db.add(Favorite(message_id=message_id))
        return True


def list_favorites(limit: int = 200, offset: int = 0) -> list[Message]:
    with session_scope() as db:
        stmt = (
            select(Message)
            .join(Favorite, Favorite.message_id == Message.id)
            .options(selectinload(Message.media))
            .where(Message.is_deleted.is_(False))
            .order_by(Favorite.created_at.desc(), Message.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .offset(max(0, int(offset)))
        )
        return list(db.scalars(stmt))


def upsert_note(message_id: int, body: Any) -> str | None:
    if body is not None and not isinstance(body, str):
        raise ValueError("body 必须是字符串")
    with session_scope() as db:
        message = db.get(Message, message_id)
        if message is None or message.is_deleted:
            raise LookupError("消息不存在")
        note = db.get(Note, message_id)
        if body is None or not body.strip():
            if note is not None:
                db.delete(note)
            return None
        if note is None:
            note = Note(message_id=message_id, body=body)
            db.add(note)
        else:
            note.body = body
            note.updated_at = utcnow()
        return note.body


def get_folder(folder_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        folder = db.get(Folder, folder_id)
        return _folder_dict(folder) if folder is not None else None


def list_messages_by_folder(folder_id: int, limit: int = 50) -> list[Message]:
    with session_scope() as db:
        stmt = (
            select(Message)
            .join(MessageFolder, MessageFolder.message_id == Message.id)
            .options(selectinload(Message.media))
            .where(MessageFolder.folder_id == folder_id, Message.is_deleted.is_(False))
            .order_by(Message.date.desc(), Message.id.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))


def list_folders() -> list[dict[str, Any]]:
    with session_scope() as db:
        counts = dict(
            db.execute(
                select(MessageFolder.folder_id, func.count())
                .join(Message, Message.id == MessageFolder.message_id)
                .where(Message.is_deleted.is_(False))
                .group_by(MessageFolder.folder_id)
            ).all()
        )
        rows = db.scalars(select(Folder).order_by(Folder.name, Folder.id))
        return [_folder_dict(f, counts.get(f.id, 0)) for f in rows]


def create_folder(name: Any, parent_id: Any = None) -> dict[str, Any]:
    name = _clean_name(name)
    if parent_id is not None and (isinstance(parent_id, bool) or not isinstance(parent_id, int)):
        raise ValueError("parent_id 必须是整数")
    with session_scope() as db:
        if parent_id is not None and db.get(Folder, parent_id) is None:
            raise LookupError("父文件夹不存在")
        folder = Folder(name=name, parent_id=parent_id)
        db.add(folder)
        db.flush()
        return _folder_dict(folder, 0)


def update_folder(
    folder_id: int,
    name: Any = _UNSET,
    parent_id: Any = _UNSET,
) -> dict[str, Any]:
    with session_scope() as db:
        folder = db.get(Folder, folder_id)
        if folder is None:
            raise LookupError("文件夹不存在")

        if name is not _UNSET:
            folder.name = _clean_name(name)

        if parent_id is not _UNSET:
            if parent_id is not None and (
                isinstance(parent_id, bool) or not isinstance(parent_id, int)
            ):
                raise ValueError("parent_id 必须是整数")
            if parent_id is not None:
                if parent_id == folder_id:
                    raise ValueError("不能把文件夹移动到自身或其子文件夹")
                if db.get(Folder, parent_id) is None:
                    raise LookupError("父文件夹不存在")
                seen: set[int] = set()
                current: int | None = parent_id
                while current is not None and current not in seen:
                    if current == folder_id:
                        raise ValueError("不能把文件夹移动到自身或其子文件夹")
                    seen.add(current)
                    ancestor = db.get(Folder, current)
                    current = ancestor.parent_id if ancestor is not None else None
            folder.parent_id = parent_id

        db.flush()
        count = db.scalar(
            select(func.count())
            .select_from(MessageFolder)
            .join(Message, Message.id == MessageFolder.message_id)
            .where(MessageFolder.folder_id == folder_id, Message.is_deleted.is_(False))
        )
        return _folder_dict(folder, int(count or 0))


def add_messages_to_folder(folder_id: int, message_ids: Any) -> int:
    if not isinstance(message_ids, list):
        raise ValueError("message_ids 必须是整数数组")
    ids: list[int] = []
    seen: set[int] = set()
    for raw in message_ids:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError("message_ids 必须是整数数组")
        if raw not in seen:
            seen.add(raw)
            ids.append(raw)

    with session_scope() as db:
        if db.get(Folder, folder_id) is None:
            raise LookupError("文件夹不存在")
        if not ids:
            return 0
        existing = set(
            db.scalars(
                select(Message.id).where(Message.id.in_(ids), Message.is_deleted.is_(False))
            )
        )
        missing = [i for i in ids if i not in existing]
        if missing:
            raise LookupError(f"消息不存在: {missing}")
        linked = set(
            db.scalars(
                select(MessageFolder.message_id).where(
                    MessageFolder.folder_id == folder_id,
                    MessageFolder.message_id.in_(ids),
                )
            )
        )
        added = 0
        for message_id in ids:
            if message_id not in linked:
                db.add(MessageFolder(message_id=message_id, folder_id=folder_id))
                added += 1
        return added


def delete_folder(folder_id: int) -> bool:
    with session_scope() as db:
        folder = db.get(Folder, folder_id)
        if folder is None:
            raise LookupError("文件夹不存在")
        for child in db.scalars(select(Folder).where(Folder.parent_id == folder_id)):
            child.parent_id = None
        db.execute(delete(MessageFolder).where(MessageFolder.folder_id == folder_id))
        db.execute(
            delete(ShareLink).where(
                ShareLink.scope_type == "folder", ShareLink.scope_id == folder_id
            )
        )
        db.delete(folder)
        return True


def set_messages_favorite(message_ids: list[int], favorite: bool) -> int:
    with session_scope() as db:
        existing = set(
            db.scalars(
                select(Message.id).where(
                    Message.id.in_(message_ids), Message.is_deleted.is_(False)
                )
            )
        )
        for message_id in message_ids:
            if message_id not in existing:
                continue
            row = db.get(Favorite, message_id)
            if favorite and row is None:
                db.add(Favorite(message_id=message_id))
            elif not favorite and row is not None:
                db.delete(row)
        return len(existing)


def add_tag_to_messages(message_ids: list[int], tag_name: Any) -> int:
    name = _clean_name(tag_name, "标签名").lstrip("#").strip()
    if not name:
        raise ValueError("标签名不能为空")
    with session_scope() as db:
        existing = set(
            db.scalars(
                select(Message.id).where(
                    Message.id.in_(message_ids), Message.is_deleted.is_(False)
                )
            )
        )
        if not existing:
            return 0
        tag = db.scalar(select(Tag).where(Tag.name == name))
        if tag is None:
            tag = Tag(name=name)
            db.add(tag)
            db.flush()
        linked = set(
            db.scalars(
                select(MessageTag.message_id).where(
                    MessageTag.tag_id == tag.id, MessageTag.message_id.in_(existing)
                )
            )
        )
        added = 0
        for message_id in existing:
            if message_id not in linked:
                db.add(MessageTag(message_id=message_id, tag_id=tag.id))
                added += 1
        return added


def get_message_detail(message_id: int) -> dict[str, Any] | None:
    with session_scope() as db:
        message = db.scalar(
            select(Message)
            .options(selectinload(Message.media))
            .where(Message.id == message_id, Message.is_deleted.is_(False))
        )
        if message is None:
            return None
        tags = list(
            db.scalars(
                select(Tag)
                .join(MessageTag, MessageTag.tag_id == Tag.id)
                .where(MessageTag.message_id == message_id)
                .order_by(Tag.name, Tag.id)
            )
        )
        favorite = db.get(Favorite, message_id)
        note = db.get(Note, message_id)
        return {
            "message": message,
            "tags": [_tag_dict(t) for t in tags],
            "is_favorite": favorite is not None,
            "note": note.body if note is not None else None,
        }
