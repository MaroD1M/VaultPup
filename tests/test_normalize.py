"""normalize 纯函数测试：用轻量假对象模拟 aiogram 消息。"""

from __future__ import annotations

from types import SimpleNamespace

from vaultpup.ingest.normalize import from_aiogram


class FakeUser(SimpleNamespace):
    @property
    def full_name(self) -> str:
        return "Alice"


def test_text_message_basic():
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=-100123, username="technews"),
        message_id=88,
        from_user=FakeUser(id=42),
        date=None,
        text="hello",
        caption=None,
        forward_origin=None,
    )
    data = from_aiogram(msg, account_id=1, source="forward")
    assert data.content_type == "text"
    assert data.text == "hello"
    assert data.message_link == "https://t.me/technews/88"
    assert data.forward_kind == "none"


def test_forward_from_channel():
    origin = SimpleNamespace(
        type="channel",
        chat=SimpleNamespace(id=-100999, title="News"),
        message_id=7,
    )
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=-100123, username=None),
        message_id=5,
        from_user=None,
        date=None,
        text="fwd",
        caption=None,
        forward_origin=origin,
    )
    data = from_aiogram(msg, account_id=1)
    assert data.forward_kind == "channel"
    assert data.forward_name == "News"
    assert data.forward_message_id == 7


def test_animated_sticker():
    sticker = SimpleNamespace(
        is_animated=True, is_video=False, file_id="f1",
        file_unique_id="u1", width=512, height=512, emoji="😀",
    )
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=1, username=None),
        message_id=2,
        from_user=None,
        date=None,
        text=None,
        caption=None,
        forward_origin=None,
        sticker=sticker,
    )
    data = from_aiogram(msg, account_id=1)
    assert data.content_type == "sticker"
    assert data.media[0].sticker_format == "tgs"


def test_photo_with_spoiler_picks_largest():
    photo = [
        SimpleNamespace(file_id="small", file_unique_id="su", width=90, height=90, file_size=1000),
        SimpleNamespace(file_id="large", file_unique_id="lu", width=1280, height=720, file_size=200000),
    ]
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=1, username=None),
        message_id=3,
        from_user=None,
        date=None,
        text=None,
        caption="cap",
        forward_origin=None,
        photo=photo,
        has_media_spoiler=True,
    )
    data = from_aiogram(msg, account_id=1)
    assert data.content_type == "photo"
    ref = data.media[0]
    assert ref.file_id == "large"
    assert ref.width == 1280
    assert ref.has_spoiler is True


def test_video_spoiler_and_metadata():
    video = SimpleNamespace(
        file_id="v", file_unique_id="vu", width=1920, height=1080,
        duration=12, mime_type="video/mp4", file_name="a.mp4", file_size=9999,
    )
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=1, username=None),
        message_id=4,
        from_user=None,
        date=None,
        text=None,
        caption=None,
        forward_origin=None,
        video=video,
        has_media_spoiler=True,
    )
    data = from_aiogram(msg, account_id=1)
    assert data.content_type == "video"
    ref = data.media[0]
    assert ref.has_spoiler is True
    assert ref.duration == 12
    assert ref.mime == "video/mp4"


def test_context_and_entities_mapping():
    entity = SimpleNamespace(type="bold", offset=0, length=2, url=None, language=None,
                             custom_emoji_id=None, user=None)
    reply = SimpleNamespace(message_id=9, quote=SimpleNamespace(text="quoted"))
    msg = SimpleNamespace(
        chat=SimpleNamespace(id=1, username=None),
        message_id=10,
        from_user=None,
        date=None,
        text="hi",
        caption=None,
        entities=[entity],
        caption_entities=[],
        forward_origin=None,
        media_group_id=555,
        reply_to_message=reply,
        message_thread_id=77,
        is_topic_message=True,
    )
    data = from_aiogram(msg, account_id=1)
    assert data.media_group_id == "555"
    assert data.reply_to_message_id == 9
    assert data.quote_text == "quoted"
    assert data.message_thread_id == 77
    assert data.is_topic_message is True
    assert data.entities == [{"type": "bold", "offset": 0, "length": 2}]
