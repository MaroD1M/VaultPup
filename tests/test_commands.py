"""管理员命令：解析、执行、鉴权与非法参数。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from vaultpup.access import commands, pending
from vaultpup.ingest import bot_ingest
from vaultpup.settings.service import get_settings_service


def _admin_message(text: str, *, uid: int = 7, chat_type: str = "private") -> SimpleNamespace:
    answers: list[str] = []

    async def _answer(value: str, reply_markup=None) -> None:
        answers.append(value)

    msg = SimpleNamespace(
        chat=SimpleNamespace(id=uid, type=chat_type),
        message_id=1,
        from_user=SimpleNamespace(id=uid, full_name="Admin", username="admin"),
        text=text,
        answer=_answer,
    )
    msg.answers = answers  # type: ignore[attr-defined]
    return msg


def test_parse_admin_command_and_callback():
    assert commands.parse_admin_command("/allow @bob").action == "allow"
    assert commands.parse_admin_command("/mode@mybot open").arg == "open"
    assert commands.parse_admin_command("/unknown x") is None
    assert commands.parse_admin_command("hello") is None
    assert commands.parse_approval_callback("approve:3") == ("approve", 3)
    assert commands.parse_approval_callback("deny:12") == ("deny", 12)
    assert commands.parse_approval_callback("approve:x") is None
    assert commands.parse_approval_callback("delete:1") is None
    assert commands.parse_menu_callback("menu:status") == "status"
    assert commands.parse_menu_callback("menu:menu") == "menu"
    assert commands.parse_menu_callback("menu:unknown") is None
    assert commands.parse_job_retry_callback("job:retry:12") == 12
    assert commands.parse_job_retry_callback("job:retry:x") is None


def test_allow_by_id_creates_rule():
    result = commands.execute_admin_command("/allow 12345", actor=7, lang="zh")
    assert result is not None and result.ok
    rules = pending.list_rules()
    assert len(rules) == 1
    assert rules[0].kind == "user"
    assert rules[0].tg_id == 12345
    assert rules[0].action == "allow"


def test_deny_by_username_creates_rule():
    result = commands.execute_admin_command("/deny @bob", actor=7, lang="en")
    assert result is not None and result.ok
    rule = pending.list_rules()[0]
    assert rule.kind == "user"
    assert rule.username == "bob"
    assert rule.action == "deny"
    assert "Denied" in result.text


def test_allow_by_link_uses_channel():
    result = commands.execute_admin_command(
        "/allow https://t.me/some_channel", actor=7, lang="zh"
    )
    assert result is not None and result.ok
    rule = pending.list_rules()[0]
    assert rule.kind == "channel"
    assert rule.username == "some_channel"
    assert rule.action == "allow"


def test_pending_and_rules_summary():
    pid = pending.observe("channel", 500, username="chan", title="A Channel")
    pending.add_rule("channel", 500, "allow", username="chan", title="A Channel")

    pending_result = commands.execute_admin_command("/pending", actor=7, lang="zh")
    assert pending_result is not None and pending_result.ok
    assert f"#{pid}" in pending_result.text
    assert "500" in pending_result.text
    assert pending_result.keyboard
    assert pending_result.keyboard[0][0][1] == f"approve:{pid}"

    rules_result = commands.execute_admin_command("/rules", actor=7, lang="zh")
    assert rules_result is not None and rules_result.ok
    assert "允许" in rules_result.text
    assert "入库" in rules_result.text
    assert "500" in rules_result.text


def test_empty_pending_and_rules():
    assert "暂无" in commands.execute_admin_command("/pending", lang="zh").text
    assert "No rules" in commands.execute_admin_command("/rules", lang="en").text


def test_mode_valid_and_invalid():
    svc = get_settings_service()
    result = commands.execute_admin_command("/mode allowlist", actor=7, lang="zh")
    assert result is not None and result.ok
    assert result.mode == "allowlist"
    assert svc.get_access_mode() == "allowlist"

    bad = commands.execute_admin_command("/mode everything", actor=7, lang="zh")
    assert bad is not None and not bad.ok
    assert svc.get_access_mode() == "allowlist"
    assert any(a.action == "access.mode" for a in pending.list_audit(limit=10))


def test_invalid_or_missing_arguments():
    assert commands.execute_admin_command("/allow", actor=7).ok is False
    assert commands.execute_admin_command("/deny", actor=7).ok is False
    assert commands.execute_admin_command("/allow https://evil.example/x", actor=7).ok is False
    assert commands.execute_admin_command("/allow ??", actor=7).ok is False
    assert pending.list_rules() == []


def test_non_admin_is_rejected_without_writes():
    result = commands.execute_admin_command(
        "/allow 123", actor=99, is_admin=False, lang="zh"
    )
    assert result is not None and not result.ok
    assert "仅管理员" in result.text
    assert pending.list_rules() == []

    mode = commands.execute_admin_command(
        "/mode open", actor=99, is_admin=False, lang="en"
    )
    assert mode is not None and not mode.ok
    assert get_settings_service().get_access_mode() == "personal"


def test_handle_command_group_is_silent_and_non_admin_rejected():
    group_msg = _admin_message("/allow 1", chat_type="group")
    asyncio.run(bot_ingest._handle_command(group_msg))
    assert group_msg.answers == []
    assert pending.list_rules() == []

    svc = get_settings_service()
    svc.set_access_mode("personal")
    svc.set_admin_tg_id(7)
    outsider = _admin_message("/allow 1", uid=99)
    asyncio.run(bot_ingest._handle_command(outsider))
    assert outsider.answers and "仅管理员" in outsider.answers[0]
    assert pending.list_rules() == []


def test_handle_command_admin_allow_wired():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    msg = _admin_message("/allow 555", uid=7)
    asyncio.run(bot_ingest._handle_command(msg))
    assert msg.answers and "已允许" in msg.answers[0]
    assert pending.list_rules()[0].tg_id == 555


class _FakeCallbackMessage:
    def __init__(self) -> None:
        self.text = "pending notification"
        self.edited = False

    async def edit_text(self, text: str, reply_markup=None) -> None:
        self.text = text
        self.edited = True

    async def edit_reply_markup(self, reply_markup=None) -> None:
        self.edited = True


class _FakeCallback:
    def __init__(self, data: str, uid: int) -> None:
        self.data = data
        self.from_user = SimpleNamespace(id=uid)
        self.message = _FakeCallbackMessage()
        self.answers: list[str | None] = []

    async def answer(self, text: str | None = None) -> None:
        self.answers.append(text)


def test_inline_callback_applies_only_for_admin():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    pid = pending.observe("user", 88, username="user88")

    outsider = _FakeCallback(f"approve:{pid}", uid=99)
    asyncio.run(bot_ingest._on_callback(outsider))
    assert pending.list_pending()
    assert outsider.message.edited is False

    admin = _FakeCallback(f"approve:{pid}", uid=7)
    asyncio.run(bot_ingest._on_callback(admin))
    assert not pending.list_pending()
    assert admin.answers == [None]
    assert admin.message.edited is True
    assert "已允许" in admin.message.text
    rule = pending.list_rules()[0]
    assert rule.action == "allow" and rule.tg_id == 88


def test_menu_help_status_recent_find_jobs_commands():
    menu = commands.execute_admin_command("/menu", actor=7, lang="zh")
    assert menu is not None and menu.ok
    assert "控制台" in menu.text
    assert menu.keyboard and menu.keyboard[0][0][1] == "menu:status"

    help_result = commands.execute_admin_command("/help", actor=7, lang="en")
    assert help_result is not None and help_result.ok
    assert "/find <query>" in help_result.text

    status = commands.execute_admin_command("/status", actor=7, lang="zh")
    assert status is not None and status.ok
    assert "归档状态" in status.text
    assert "消息：" in status.text

    assert "还没有归档" in commands.execute_admin_command("/recent", actor=7, lang="zh").text
    assert "没有找到" in commands.execute_admin_command("/find nothing", actor=7, lang="zh").text
    jobs = commands.execute_admin_command("/jobs", actor=7, lang="zh")
    assert jobs is not None and jobs.ok
    assert "任务队列" in jobs.text
    assert jobs.keyboard


def test_handle_id_and_admin_start_menu():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    ident = _admin_message("/id", uid=7)
    asyncio.run(bot_ingest._handle_command(ident))
    assert ident.answers and "Telegram ID: 7" in ident.answers[0]

    started = _admin_message("/start", uid=7)
    asyncio.run(bot_ingest._handle_command(started))
    assert started.answers and "控制台" in started.answers[0]


def test_inline_menu_callback_renders_status():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    callback = _FakeCallback("menu:status", uid=7)
    asyncio.run(bot_ingest._on_callback(callback))
    assert callback.message.edited is True
    assert "归档状态" in callback.message.text


def _callback_values(result) -> list[str]:
    assert result.keyboard
    return [data for row in result.keyboard for _text, data in row]


def test_menu_compact_structure_and_live_summary():
    from vaultpup.sync import queue

    pending.observe("user", 321, username="u321")
    job_id = queue.enqueue("download", {}, max_attempts=1)
    queue.claim()
    queue.fail(job_id, "boom")

    menu = commands.execute_admin_command("/menu", actor=7, lang="en")
    assert menu is not None and menu.ok
    lines = menu.text.splitlines()
    assert lines[0] == "🛡 VaultPup Console"
    assert len(lines) == 2
    assert "0 messages" in menu.text
    assert "1 pending" in menu.text
    assert "1 failed" in menu.text
    assert _callback_values(menu) == [
        "menu:status", "menu:pending", "menu:recent", "menu:jobs",
        "menu:security", "menu:media", "menu:help",
    ]
    assert all(len(text) <= 24 for row in menu.keyboard for text, _data in row)


@pytest.mark.parametrize(
    ("command", "current"),
    [
        ("/status", "status"),
        ("/pending", "pending"),
        ("/recent", "recent"),
        ("/jobs", "jobs"),
        ("/help", "help"),
    ],
)
def test_subviews_have_back_refresh_menu_navigation(command, current):
    result = commands.execute_admin_command(command, actor=7, lang="en")
    assert result is not None and result.ok
    values = _callback_values(result)
    assert "menu:menu" in values
    assert f"menu:{current}" in values
    labels = [text for row in result.keyboard for text, _data in row]
    assert any("Back" in label for label in labels)
    assert any("Refresh" in label for label in labels)
    assert any("Menu" in label for label in labels)


def test_pending_view_has_allow_deny_and_navigation():
    pid = pending.observe("user", 4242, username="u4242")
    result = commands.execute_admin_command("/pending", actor=7, lang="en")
    assert result is not None and result.ok
    assert f"#{pid}" in result.text
    values = _callback_values(result)
    assert f"approve:{pid}" in values
    assert f"deny:{pid}" in values
    assert values[-3:] == ["menu:menu", "menu:pending", "menu:menu"]


def test_jobs_view_has_retry_and_navigation():
    from vaultpup.sync import queue

    job_id = queue.enqueue("download", {}, max_attempts=1)
    queue.claim()
    queue.fail(job_id, "boom")

    result = commands.execute_admin_command("/jobs", actor=7, lang="zh")
    assert result is not None and result.ok
    assert f"#{job_id}" in result.text
    assert "boom" in result.text
    values = _callback_values(result)
    assert f"job:retry:{job_id}" in values
    assert "menu:jobs" in values
    assert "menu:menu" in values


def test_help_is_grouped_and_has_navigation():
    result = commands.execute_admin_command("/help", actor=7, lang="en")
    assert result is not None and result.ok
    lines = [line.strip() for line in result.text.splitlines()]
    assert all(any(line.endswith(group) for line in lines) for group in (
        "Browse", "Access", "Settings", "Tools"
    ))
    assert "/find <query>" in result.text
    values = _callback_values(result)
    assert "menu:help" in values
    assert "menu:menu" in values


def test_help_single_command_has_usage_example_and_permission():
    result = commands.execute_admin_command("/help find", actor=7, lang="en")
    assert result is not None and result.ok
    assert "Usage: /find <query>" in result.text
    assert "Example: /find design" in result.text
    assert "Permission: admin only" in result.text

    unknown = commands.execute_admin_command("/help nope", actor=7, lang="zh")
    assert unknown is not None and not unknown.ok
    assert "未找到命令" in unknown.text


def test_inline_help_and_back_edit_in_place_with_brief_answer():
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    svc.set_plain("language", "en")

    help_cb = _FakeCallback("menu:help", uid=7)
    asyncio.run(bot_ingest._on_callback(help_cb))
    assert help_cb.message.edited is True
    assert "Command help" in help_cb.message.text
    assert help_cb.answers == [None]

    back_cb = _FakeCallback("menu:menu", uid=7)
    asyncio.run(bot_ingest._on_callback(back_cb))
    assert back_cb.message.edited is True
    assert "VaultPup Console" in back_cb.message.text
    assert back_cb.answers == [None]


def test_inline_job_retry_refreshes_in_place():
    from vaultpup.sync import queue

    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    job_id = queue.enqueue("download", {}, max_attempts=1)
    queue.claim()
    queue.fail(job_id, "boom")

    callback = _FakeCallback(f"job:retry:{job_id}", uid=7)
    asyncio.run(bot_ingest._on_callback(callback))
    assert callback.answers == ["已重试。"]
    assert callback.message.edited is True
    assert "任务队列" in callback.message.text
    assert queue.list_jobs()[0].status == "pending"


def test_sync_commands_sets_default_and_admin_scope():
    pytest.importorskip("aiogram")
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    svc.set_plain("language", "en")

    class FakeBot:
        def __init__(self) -> None:
            self.calls: list[tuple[list[str], object]] = []

        async def set_my_commands(self, commands, scope=None) -> None:
            self.calls.append(([item.command for item in commands], scope))

    bot = FakeBot()
    assert asyncio.run(bot_ingest.sync_commands(bot)) is True
    assert bot.calls[0][1] is None
    assert bot.calls[0][0] == ["start", "id"]
    assert bot.calls[1][1] is not None
    assert {"menu", "status", "find", "jobs", "help"} <= set(bot.calls[1][0])


def test_backup_command_confirmation_and_callback(tmp_path, monkeypatch):
    svc = get_settings_service()
    svc.set_admin_tg_id(7)
    svc.set_plain("language", "en")

    assert commands.parse_backup_callback("backup:confirm") == "confirm"
    assert commands.parse_backup_callback("backup:cancel") == "cancel"
    assert commands.parse_backup_callback("backup:other") is None

    confirm = commands.execute_admin_command("/backup create", actor=7, lang="en")
    assert confirm is not None and confirm.ok
    values = _callback_values(confirm)
    assert "backup:confirm" in values and "backup:cancel" in values

    archive = tmp_path / "vaultpup-backup.tar.gz"
    archive.write_bytes(b"x" * 2048)
    monkeypatch.setattr("vaultpup.export.backup.create_backup", lambda: archive)

    callback = _FakeCallback("backup:confirm", uid=7)
    asyncio.run(bot_ingest._on_callback(callback))
    assert callback.message.edited is True
    assert "Backup created" in callback.message.text
    assert any(answer and "Creating backup" in answer for answer in callback.answers)
    assert pending.list_audit(10, action="backup.create")

    cancelled = _FakeCallback("backup:cancel", uid=7)
    asyncio.run(bot_ingest._on_callback(cancelled))
    assert cancelled.message.edited is True
    assert "Backup cancelled" in cancelled.message.text
