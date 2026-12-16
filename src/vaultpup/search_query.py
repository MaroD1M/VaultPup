"""R8.1 搜索查询语法：解析 ``from:``/``type:`` 等操作符并解析名称。

解析器只负责把原始查询拆成过滤条件与剩余自由文本，不触碰数据库；名称相关的
``tag:``/``folder:``/``chat:`` 由本模块的解析函数在路由层按需解析成数据库 id。
非法值不会抛异常，而是回退到自由文本并记录 warning，避免搜索框输入导致 500。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import func, select

from vaultpup.db.models import Chat, Folder, Tag
from vaultpup.db.session import session_scope

CONTENT_TYPES = frozenset(
    {
        "text",
        "photo",
        "video",
        "animation",
        "document",
        "audio",
        "voice",
        "sticker",
        "video_note",
    }
)

_OPERATORS = frozenset({"from", "type", "has", "before", "after", "tag", "folder", "chat"})
_MEDIA_VALUES = frozenset({"media"})
_QUOTES = {'"', "'"}


@dataclass
class ParsedQuery:
    """解析后的查询：过滤字段 + 剩余自由文本 + 非致命的语法提示。"""

    text: str = ""
    sender: str | None = None
    content_type: str | None = None
    has_media: bool | None = None
    after: date | None = None
    before: date | None = None
    tag: str | None = None
    folder: str | None = None
    chat: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def has_filters(self) -> bool:
        return any(
            value is not None
            for value in (
                self.sender,
                self.content_type,
                self.has_media,
                self.after,
                self.before,
                self.tag,
                self.folder,
                self.chat,
            )
        )


@dataclass(slots=True)
class _Token:
    raw: str
    value: str
    quoted: bool


def _tokenize(raw: str) -> tuple[list[_Token], list[str]]:
    """按空白拆分，支持单/双引号包裹的值与反斜杠转义。"""
    tokens: list[_Token] = []
    warnings: list[str] = []
    index = 0
    length = len(raw)
    while index < length:
        if raw[index].isspace():
            index += 1
            continue
        start = index
        value: list[str] = []
        quote: str | None = None
        while index < length:
            char = raw[index]
            if quote is not None:
                if char == "\\" and index + 1 < length:
                    index += 1
                    value.append(raw[index])
                    index += 1
                    continue
                if char == quote:
                    quote = None
                    index += 1
                    continue
                value.append(char)
                index += 1
                continue
            if char in _QUOTES:
                quote = char
                index += 1
                continue
            if char.isspace():
                break
            value.append(char)
            index += 1
        if quote is not None:
            warnings.append("unterminated quote")
        tokens.append(
            _Token(
                raw=raw[start:index],
                value="".join(value),
                quoted=raw[start] in _QUOTES,
            )
        )
    return tokens, warnings


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_query(raw: str | None) -> ParsedQuery:
    """解析搜索语法；无法识别的操作符/值会保留为自由文本。"""
    result = ParsedQuery()
    tokens, warnings = _tokenize(raw or "")
    result.warnings.extend(warnings)
    free_text: list[str] = []

    for token in tokens:
        if token.quoted:
            free_text.append(token.value)
            continue
        key, separator, value = token.value.partition(":")
        operator = key.lower()
        if not separator or operator not in _OPERATORS:
            free_text.append(token.value)
            continue
        if not value:
            result.warnings.append(f"empty value for {operator}:")
            free_text.append(token.value)
            continue

        if operator == "from":
            result.sender = value
        elif operator == "type":
            content_type = value.lower()
            if content_type in CONTENT_TYPES:
                result.content_type = content_type
            else:
                result.warnings.append(f"unknown content type: {value}")
                free_text.append(token.value)
        elif operator == "has":
            media = value.lower()
            if media in _MEDIA_VALUES:
                result.has_media = True
            else:
                result.warnings.append(f"unsupported has value: {value}")
                free_text.append(token.value)
        elif operator == "before":
            parsed_date = _parse_date(value)
            if parsed_date is None:
                result.warnings.append(f"invalid date: {value}")
                free_text.append(token.value)
            else:
                result.before = parsed_date
        elif operator == "after":
            parsed_date = _parse_date(value)
            if parsed_date is None:
                result.warnings.append(f"invalid date: {value}")
                free_text.append(token.value)
            else:
                result.after = parsed_date
        elif operator == "tag":
            result.tag = value
        elif operator == "folder":
            result.folder = value
        elif operator == "chat":
            result.chat = value

    result.text = " ".join(part for part in free_text if part).strip()
    return result


def _lookup_id(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def resolve_tag_id(value: str | None) -> int | None:
    """按 id 或名称（大小写不敏感）解析标签。"""
    text = (value or "").strip()
    if not text:
        return None
    with session_scope() as db:
        numeric = _lookup_id(text)
        if numeric is not None:
            tag = db.get(Tag, numeric)
            if tag is not None:
                return tag.id
        tag = db.scalar(
            select(Tag).where(func.lower(Tag.name) == text.lower()).order_by(Tag.id)
        )
        return tag.id if tag is not None else None


def resolve_folder_id(value: str | None) -> int | None:
    """按 id 或名称（大小写不敏感）解析文件夹，重名时取 id 最小者。"""
    text = (value or "").strip()
    if not text:
        return None
    with session_scope() as db:
        numeric = _lookup_id(text)
        if numeric is not None:
            folder = db.get(Folder, numeric)
            if folder is not None:
                return folder.id
        folder = db.scalar(
            select(Folder).where(func.lower(Folder.name) == text.lower()).order_by(Folder.id)
        )
        return folder.id if folder is not None else None


def resolve_chat_id(value: str | None) -> int | None:
    """按 tg_chat_id、@username 或标题解析来源聊天。"""
    text = (value or "").strip()
    if not text:
        return None
    numeric = _lookup_id(text)
    if numeric is not None:
        return numeric
    username = text[1:] if text.startswith("@") else text
    with session_scope() as db:
        chat = db.scalar(
            select(Chat)
            .where(func.lower(Chat.username) == username.lower())
            .order_by(Chat.id)
        )
        if chat is not None:
            return chat.tg_chat_id
        chat = db.scalar(
            select(Chat).where(func.lower(Chat.title) == text.lower()).order_by(Chat.id)
        )
        return chat.tg_chat_id if chat is not None else None
