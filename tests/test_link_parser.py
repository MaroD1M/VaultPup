import pytest

from vaultpup.ingest.link_parser import parse


def test_public_channel_message():
    t = parse("https://t.me/durov/1")
    assert t.kind == "public"
    assert t.user == "durov"
    assert t.message_id == 1


def test_private_message_link():
    t = parse("https://t.me/c/123456789/42")
    assert t.kind == "private"
    assert t.internal_id == 123456789
    assert t.message_id == 42


def test_invite_link():
    t = parse("https://t.me/+AbCdEf123")
    assert t.kind == "invite"


def test_reject_non_telegram_host():
    with pytest.raises(ValueError):
        parse("https://evil.example.com/c/1/2")
