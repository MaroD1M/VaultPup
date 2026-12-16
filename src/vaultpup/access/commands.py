"""管理员 bot 命令解析与执行（/allow /deny /pending /rules /mode）。

这里只包含纯逻辑：不依赖 aiogram，不直接发送消息，便于单元测试。
bot_ingest 负责鉴权、调用本模块并把 ``CommandResult.text`` 发回私聊。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from vaultpup.access import pending as pending_mod
from vaultpup.ingest.link_parser import parse as parse_link

APPROVE_PREFIX = "approve:"
DENY_PREFIX = "deny:"
BACKUP_PREFIX = "backup:"

_MAX_ITEMS = 20
_MAX_TITLE = 40
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")


@dataclass(slots=True)
class AdminCommand:
    action: str
    arg: str | None = None


@dataclass(slots=True)
class CommandResult:
    action: str
    ok: bool
    text: str
    pending_id: int | None = None
    rule_id: int | None = None
    mode: str | None = None
    keyboard: list[list[tuple[str, str]]] | None = None


def parse_admin_command(text: str) -> AdminCommand | None:
    text = text.strip()
    if not text.startswith("/"):
        return None
    parts = text[1:].split(maxsplit=1)
    name = parts[0].split("@", 1)[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else None
    if name in (
        "allow",
        "deny",
        "mode",
        "pending",
        "rules",
        "menu",
        "help",
        "status",
        "recent",
        "find",
        "jobs",
        "stats",
        "media",
        "security",
        "backup",
    ):
        return AdminCommand(action=name, arg=arg)
    return None


def parse_approval_callback(data: str) -> tuple[str, int] | None:
    """解析 ``approve:<id>`` / ``deny:<id>`` 内联回调。"""
    action, sep, raw = (data or "").partition(":")
    if not sep or action not in ("approve", "deny"):
        return None
    try:
        pending_id = int(raw)
    except (TypeError, ValueError):
        return None
    if pending_id <= 0:
        return None
    return action, pending_id


def parse_menu_callback(data: str) -> str | None:
    """解析 ``menu:<action>`` 菜单回调。"""
    action, sep, _rest = (data or "").partition(":")
    if not sep or action != "menu":
        return None
    value = _rest.strip()
    if value in {
        "menu", "status", "pending", "recent", "jobs",
        "stats", "media", "security", "backup", "help",
    }:
        return value
    return None


def parse_job_retry_callback(data: str) -> int | None:
    """解析 ``job:retry:<id>`` 回调。"""
    parts = (data or "").split(":", 2)
    if len(parts) != 3 or parts[0] != "job" or parts[1] != "retry":
        return None
    try:
        job_id = int(parts[2])
    except (TypeError, ValueError):
        return None
    return job_id if job_id > 0 else None


def parse_backup_callback(data: str) -> str | None:
    """解析 ``backup:confirm`` / ``backup:cancel`` 回调。"""
    action, sep, value = (data or "").partition(":")
    if not sep or action != "backup":
        return None
    value = value.strip()
    return value if value in ("confirm", "cancel") else None


def resolve_target(arg: str) -> tuple[str, int | None, str | None]:
    """把 '@user' / 'chat_id' / 't.me 链接' 解析为 (kind, tg_id, username)。"""
    if arg.startswith("@"):
        return "user", None, arg[1:]
    if arg.startswith("http") or arg.startswith("t.me"):
        t = parse_link(arg if arg.startswith("http") else f"https://{arg}")
        if t.kind == "public" and t.user:
            return "channel", None, t.user
    try:
        return "chat", int(arg), None
    except ValueError:
        return "user", None, arg


def _t(lang: str, zh: str, en: str) -> str:
    return zh if lang == "zh" else en


def _mode_label(lang: str, mode: str) -> str:
    labels = {
        "personal": ("仅管理员", "Admin only"),
        "admin": ("仅管理员", "Admin only"),
        "allowlist": ("管理员 + 白名单", "Admin + allowlist"),
        "open": ("开放（高风险）", "Open (risky)"),
    }
    zh, en = labels.get(mode, (mode, mode))
    return _t(lang, zh, en)


def _action_label(lang: str, action: str) -> str:
    if action == "allow":
        return _t(lang, "允许", "allow")
    if action == "deny":
        return _t(lang, "拒绝", "deny")
    return action


def _scope_label(lang: str, scope: str) -> str:
    return _t(lang, "入库", "ingest") if scope == "ingest" else _t(lang, "同步", "sync")


def _job_status_label(lang: str, status: str) -> str:
    labels = {
        "pending": ("排队", "pending"),
        "running": ("执行中", "running"),
        "done": ("完成", "done"),
        "failed": ("失败", "failed"),
    }
    zh, en = labels.get(status, (status, status))
    return _t(lang, zh, en)


def _job_type_label(lang: str, job_type: str) -> str:
    labels = {
        "download": ("下载", "download"),
        "transcode": ("转码", "transcode"),
        "custom_emoji": ("自定义表情", "custom emoji"),
        "avatar": ("头像", "avatar"),
        "sync": ("同步", "sync"),
    }
    zh, en = labels.get(job_type, (job_type, job_type))
    return _t(lang, zh, en)


def _rule_kind(kind: str, tg_id: int | None) -> str:
    """把 ``resolve_target`` 的通用 chat 类型细化为入库判定使用的类型。"""
    if kind != "chat" or tg_id is None:
        return kind
    if tg_id >= 0:
        return "user"
    if str(tg_id).startswith("-100"):
        return "channel"
    return "group"


def _describe(kind: str, tg_id: int | None, username: str | None, title: str | None) -> str:
    if tg_id is not None:
        label = f"{kind}:{tg_id}"
    elif username:
        label = f"{kind}:@{username}"
    else:
        label = kind
    if title:
        text = title if len(title) <= _MAX_TITLE else title[: _MAX_TITLE - 1] + "…"
        label += f" ({text})"
    return label


def _label(kind: str, tg_id: int | None, username: str | None) -> str:
    if username:
        return f"@{username}"
    if tg_id is not None:
        return str(tg_id)
    return kind


def _apply_rule(action: str, arg: str, *, actor: str | None, lang: str) -> CommandResult:
    try:
        kind, tg_id, username = resolve_target(arg)
    except (TypeError, ValueError):
        return CommandResult(
            action,
            False,
            _t(lang, f"参数无效。用法：/{action} <@user|chat_id|t.me链接>",
               f"Invalid argument. Usage: /{action} <@user|chat_id|t.me link>"),
        )
    kind = _rule_kind(kind, tg_id)
    if tg_id is None and (not username or not _USERNAME_RE.match(username)):
        return CommandResult(
            action,
            False,
            _t(lang, f"参数无效。用法：/{action} <@user|chat_id|t.me链接>",
               f"Invalid argument. Usage: /{action} <@user|chat_id|t.me link>"),
        )
    rule_id = pending_mod.add_rule(kind, tg_id, action, username=username, actor=actor)
    label = _label(kind, tg_id, username)
    if action == "allow":
        text = _t(lang, f"已允许 {label}。", f"Allowed {label}.")
    else:
        text = _t(lang, f"已拒绝 {label}。", f"Denied {label}.")
    return CommandResult(action, True, text, rule_id=rule_id)


def _short(value: str | None, limit: int = 160) -> str:
    text = " ".join((value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _date(value: object) -> str:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    from vaultpup.settings.service import get_settings_service

    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    from datetime import tzinfo

    tz: tzinfo = timezone.utc
    try:
        tz = ZoneInfo(get_settings_service().get_timezone())
    except Exception:  # noqa: BLE001 - 时区异常不应影响命令输出
        tz = timezone.utc
    return value.astimezone(tz).strftime("%m-%d %H:%M")


def _deep_link(message: object, base_url: str | None) -> str | None:
    from vaultpup.settings.service import build_message_deep_link

    if not base_url:
        return None
    return build_message_deep_link(getattr(message, "id", None), base_url, absolute=True)


def _message_line(
    message: object, base_url: str | None = None, lang: str = "zh"
) -> str:
    raw_text = getattr(message, "text", None) or getattr(message, "caption", None)
    text = raw_text or f"[{getattr(message, 'content_type', 'message')}]"
    if raw_text:
        text = f"{_t(lang, '【原文】', '[original] ')}{text}"
    source = (
        getattr(message, "forward_name", None)
        or getattr(message, "sender_name", None)
        or getattr(message, "chat_title", None)
        or str(getattr(message, "tg_chat_id", "") or "")
    )
    media = getattr(message, "media", None) or []
    suffix = f" · {len(media)} media" if media else ""
    line = (
        f"#{getattr(message, 'id', '?')} · {_date(getattr(message, 'date', None))} · "
        f"{_short(source, 40)}{suffix}\n{_short(text)}"
    )
    link = _deep_link(message, base_url)
    return f"{line}\n{link}" if link else line


def _compact_message_line(
    message: object, base_url: str | None = None, lang: str = "zh"
) -> str:
    """单行紧凑摘要，用于最近归档列表。"""
    raw_text = getattr(message, "text", None) or getattr(message, "caption", None)
    text = raw_text or f"[{getattr(message, 'content_type', 'message')}]"
    if raw_text:
        text = f"{_t(lang, '【原文】', '[original] ')}{text}"
    source = (
        getattr(message, "forward_name", None)
        or getattr(message, "sender_name", None)
        or getattr(message, "chat_title", None)
        or str(getattr(message, "tg_chat_id", "") or "")
    )
    media = getattr(message, "media", None) or []
    suffix = f" · 📎{len(media)}" if media else ""
    line = _short(
        f"#{getattr(message, 'id', '?')} · {_date(getattr(message, 'date', None))} · "
        f"{_short(source, 28)}{suffix} — {_short(text, 60)}",
        140,
    )
    link = _deep_link(message, base_url)
    return f"{line}\n{link}" if link else line


def _nav_rows(lang: str, current: str) -> list[list[tuple[str, str]]]:
    """统一子视图导航：返回上一级（菜单）、刷新当前、再次回到菜单。"""
    return [
        [
            (_t(lang, "← 返回", "← Back"), "menu:menu"),
            (_t(lang, "⟳ 刷新", "⟳ Refresh"), f"menu:{current}"),
        ],
        [(_t(lang, "☰ 菜单", "☰ Menu"), "menu:menu")],
    ]


def _menu_counts() -> tuple[int, int, int]:
    try:
        from vaultpup.db.repository import archive_stats
        from vaultpup.sync import queue

        stats = archive_stats()
        jobs = queue.stats()
        pending_count = len(pending_mod.list_pending(limit=100))
        return int(stats.get("messages", 0)), pending_count, int(jobs.get("failed", 0))
    except Exception:  # noqa: BLE001 - 菜单不应因统计失败而不可用
        return 0, 0, 0


def _menu_summary(lang: str) -> str:
    messages, pending_count, failed = _menu_counts()
    if lang == "zh":
        return f"📥 {messages} 条 · ⏳ {pending_count} 待审批 · ⚠️ {failed} 失败"
    return f"📥 {messages} messages · ⏳ {pending_count} pending · ⚠️ {failed} failed"


def _menu_result(lang: str) -> CommandResult:
    text = "\n".join([
        _t(lang, "🛡 VaultPup 控制台", "🛡 VaultPup Console"),
        _menu_summary(lang),
    ])
    keyboard = [
        [
            (_t(lang, "📊 状态", "📊 Status"), "menu:status"),
            (_t(lang, "⏳ 待审批", "⏳ Pending"), "menu:pending"),
        ],
        [
            (_t(lang, "🗂 最近", "🗂 Recent"), "menu:recent"),
            (_t(lang, "⚠️ 失败任务", "⚠️ Failed"), "menu:jobs"),
        ],
        [
            (_t(lang, "🛡 安全观察", "🛡 Security"), "menu:security"),
            (_t(lang, "🎞 媒体队列", "🎞 Media"), "menu:media"),
        ],
        [(_t(lang, "❓ 帮助", "❓ Help"), "menu:help")],
    ]
    return CommandResult("menu", True, text, keyboard=keyboard)


# 命令帮助目录：(分组, 用法, 中文说明, 英文说明, 中文示例, 英文示例, 是否仅管理员)
_HELP_SPECS: dict[str, tuple[str, str, str, str, str, str, bool]] = {
    "status": ("browse", "/status", "归档与任务概览", "Archive and job summary", "/status", "/status", True),
    "recent": ("browse", "/recent [n]", "最近归档消息", "Recent archived messages", "/recent 5", "/recent 5", True),
    "find": ("browse", "/find <query>", "全文搜索归档", "Full-text search", "/find 设计稿", "/find design", True),
    "jobs": ("browse", "/jobs", "任务队列与重试", "Job queue and retries", "/jobs", "/jobs", True),
    "media": ("browse", "/media", "媒体队列阶段与失败", "Media queue stages and failures", "/media", "/media", True),
    "pending": ("access", "/pending", "待审批来源", "Pending sources", "/pending", "/pending", True),
    "rules": ("access", "/rules", "白名单/拒绝规则", "Allow/deny rules", "/rules", "/rules", True),
    "allow": ("access", "/allow <@user|id|link>", "允许来源入库", "Allow a source", "/allow @alice", "/allow @alice", True),
    "deny": ("access", "/deny <@user|id|link>", "拒绝来源", "Deny a source", "/deny -100123", "/deny -100123", True),
    "mode": ("settings", "/mode <personal|allowlist|open>", "访问模式：personal/allowlist/open", "Access mode: personal/allowlist/open", "/mode allowlist", "/mode allowlist", True),
    "backup": ("settings", "/backup [create]", "备份状态；create 触发创建", "Backup status; create starts a backup", "/backup", "/backup create", True),
    "security": ("tools", "/security", "安全观察摘要", "Security observation summary", "/security", "/security", True),
    "stats": ("tools", "/stats", "归档统计与队列指标", "Archive stats and queue metrics", "/stats", "/stats", True),
    "help": ("tools", "/help [command]", "帮助；加命令查看示例", "Help; add a command for examples", "/help find", "/help find", False),
    "id": ("tools", "/id", "查看 Telegram ID", "Show Telegram ID", "/id", "/id", False),
    "start": ("tools", "/start", "打开菜单", "Open the menu", "/start", "/start", False),
    "menu": ("tools", "/menu", "管理员控制台", "Admin console", "/menu", "/menu", True),
}
_HELP_GROUP_TITLES = {
    "browse": ("🗂 浏览", "🗂 Browse"),
    "access": ("✅ 审批", "✅ Access"),
    "settings": ("⚙️ 设置", "⚙️ Settings"),
    "tools": ("🧰 工具", "🧰 Tools"),
}


def _help_spec_line(lang: str, name: str) -> str:
    _group, usage, zh, en, _zh_ex, _en_ex, _admin = _HELP_SPECS[name]
    return f"{usage} — {_t(lang, zh, en)}"


def _help_result(lang: str, command: str | None = None) -> CommandResult:
    raw = (command or "").strip().lstrip("/")
    name = raw.split(maxsplit=1)[0].lower() if raw else ""
    if name:
        spec = _HELP_SPECS.get(name)
        if spec is None:
            text = _t(
                lang,
                f"未找到命令 /{name}。发送 /help 查看全部命令。",
                f"Unknown command /{name}. Send /help for the full list.",
            )
            return CommandResult("help", False, text, keyboard=_nav_rows(lang, "help"))
        _group, usage, zh, en, zh_ex, en_ex, admin_only = spec
        lines = [
            _t(lang, f"📖 /{name}", f"📖 /{name}"),
            f"{_t(lang, '用法', 'Usage')}: {usage}",
            _t(lang, zh, en),
            f"{_t(lang, '示例', 'Example')}: {_t(lang, zh_ex, en_ex)}",
            _t(
                lang,
                "权限: " + ("仅管理员" if admin_only else "所有人"),
                "Permission: " + ("admin only" if admin_only else "everyone"),
            ),
        ]
        return CommandResult("help", True, "\n".join(lines), keyboard=_nav_rows(lang, "help"))

    lines = [_t(lang, "📖 命令帮助", "📖 Command help")]
    for group in ("browse", "access", "settings", "tools"):
        title = _t(lang, *_HELP_GROUP_TITLES[group])
        members = [
            _help_spec_line(lang, key)
            for key, spec in _HELP_SPECS.items()
            if spec[0] == group
        ]
        if members:
            lines.append("")
            lines.append(title)
            lines.extend(f"· {line}" for line in members)
    lines.append("")
    lines.append(
        _t(
            lang,
            "发送 /help <命令> 查看单命令示例与权限。命令名固定为英文，示例/说明随语言切换；来源标题与正文保留原文。",
            "Send /help <command> for usage, example and permission. Command names stay English; examples/labels follow the language. Source titles and bodies are kept as original.",
        )
    )
    return CommandResult("help", True, "\n".join(lines), keyboard=_nav_rows(lang, "help"))


def _status_result(lang: str) -> CommandResult:
    from vaultpup.access import pending as pending_mod
    from vaultpup.db.repository import archive_stats
    from vaultpup.sync import queue

    stats = archive_stats()
    job_stats = queue.stats()
    pending_count = len(pending_mod.list_pending(limit=100))
    failed_jobs = job_stats.get("failed", 0)
    text = _t(
        lang,
        "📊 归档状态\n"
        f"消息：{stats['messages']} · 来源：{stats['sources']} · 媒体：{stats['media']}\n"
        f"回收站：{stats['trash']} · 待审批：{pending_count}\n"
        f"任务：pending {job_stats.get('pending', 0)} · running {job_stats.get('running', 0)} · failed {failed_jobs}",
        "📊 Archive status\n"
        f"Messages: {stats['messages']} · Sources: {stats['sources']} · Media: {stats['media']}\n"
        f"Trash: {stats['trash']} · Pending approvals: {pending_count}\n"
        f"Jobs: pending {job_stats.get('pending', 0)} · running {job_stats.get('running', 0)} · failed {failed_jobs}",
    )
    keyboard: list[list[tuple[str, str]]] = []
    if failed_jobs:
        keyboard.append([(_t(lang, "⚠️ 查看失败任务", "⚠️ View failed jobs"), "menu:jobs")])
    keyboard.extend(_nav_rows(lang, "status"))
    return CommandResult("status", True, text, keyboard=keyboard)


def _recent_result(lang: str, limit: int = 5) -> CommandResult:
    from vaultpup.db.repository import list_messages
    from vaultpup.settings.service import get_settings_service

    base_url = get_settings_service().get_public_base_url()
    rows = list_messages(limit=max(1, min(limit, 5)))
    if not rows:
        return CommandResult(
            "recent",
            True,
            _t(lang, "🗂 还没有归档消息。", "🗂 No archived messages yet."),
            keyboard=_nav_rows(lang, "recent"),
        )
    body = "\n".join(_compact_message_line(row, base_url, lang) for row in rows)
    return CommandResult(
        "recent",
        True,
        _t(lang, f"🗂 最近 {len(rows)} 条归档\n{body}", f"🗂 Recent {len(rows)} items\n{body}"),
        keyboard=_nav_rows(lang, "recent"),
    )


def _find_result(lang: str, query: str) -> CommandResult:
    from vaultpup.db.repository import get_message
    from vaultpup.db.search import search_messages
    from vaultpup.settings.service import get_settings_service

    base_url = get_settings_service().get_public_base_url()
    ids = search_messages(query, limit=5)
    rows = [row for mid in ids if (row := get_message(mid)) is not None]
    if not rows:
        return CommandResult(
            "find",
            True,
            _t(lang, f"🔎 没有找到：{_short(query, 60)}", f"🔎 No matches for: {_short(query, 60)}"),
            keyboard=[[(_t(lang, "☰ 菜单", "☰ Menu"), "menu:menu")]],
        )
    body = "\n\n".join(_message_line(row, base_url, lang) for row in rows)
    return CommandResult(
        "find",
        True,
        _t(lang, f"🔎 搜索：{_short(query, 60)}\n\n{body}", f"🔎 Search: {_short(query, 60)}\n\n{body}"),
        keyboard=[[(_t(lang, "☰ 菜单", "☰ Menu"), "menu:menu")]],
    )


def _jobs_result(lang: str) -> CommandResult:
    from vaultpup.sync import queue

    stats = queue.stats()
    failed = queue.list_jobs("failed", limit=5)
    lines = [
        _t(lang, "⚠️ 任务队列", "⚠️ Job queue"),
        " · ".join(
            f"{_job_status_label(lang, status)} {stats.get(status, 0)}"
            for status in ("pending", "running", "failed", "done")
        ),
    ]
    keyboard: list[list[tuple[str, str]]] = []
    if failed:
        lines.append("")
        for job in failed:
            lines.append(
                f"#{job.id} · {_job_type_label(lang, job.type)} · {job.attempts}/{job.max_attempts}\n"
                f"{_short(job.last_error or '', 100)}"
            )
            keyboard.append([(_t(lang, f"⟳ 重试 #{job.id}", f"⟳ Retry #{job.id}"), f"job:retry:{job.id}")])
    else:
        lines.append(_t(lang, "✅ 没有失败任务。", "✅ No failed jobs."))
    keyboard.extend(_nav_rows(lang, "jobs"))
    return CommandResult("jobs", True, "\n".join(lines), keyboard=keyboard)


def _format_bytes(value: int | None) -> str:
    size = float(value or 0)
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    return f"{size:.0f} {units[index]}" if index == 0 else f"{size:.1f} {units[index]}"


def _security_result(lang: str) -> CommandResult:
    from vaultpup.access import security

    summary = security.summary()
    rows = security.list_events(5, status="observed")
    lines = [
        _t(lang, "🛡 安全观察", "🛡 Security observation"),
        _t(
            lang,
            f"来源 {summary['total_sources']} · 观察中 {summary['observed_sources']} · "
            f"事件 {summary['observed_events']} · 风险 {summary['risk_sources']}",
            f"Sources {summary['total_sources']} · observed {summary['observed_sources']} · "
            f"events {summary['observed_events']} · risky {summary['risk_sources']}",
        ),
    ]
    if rows:
        lines.append("")
        for row in rows:
            label = row.display_name or (
                f"@{row.username}" if row.username else f"{row.kind}:{row.tg_user_id or row.tg_chat_id}"
            )
            detail = row.command_name and f"/{row.command_name}" or row.event_type
            lines.append(f"· {_short(label, 32)} · {detail} ×{row.count}")
    else:
        lines.append(_t(lang, "暂无观察事件。", "No observations yet."))
    lines.append("")
    lines.append(
        _t(
            lang,
            "网页「安全观察」可拉白、拒绝、忽略或导出 CSV。",
            "Open Web → Security to allowlist, deny, ignore or export CSV.",
        )
    )
    return CommandResult("security", True, "\n".join(lines), keyboard=_nav_rows(lang, "security"))


def _media_result(lang: str) -> CommandResult:
    from sqlalchemy import func, select

    from vaultpup.db.models import Media
    from vaultpup.db.session import session_scope
    from vaultpup.sync import queue

    detailed = queue.stats_detailed()
    by_type = detailed.get("by_type") or {}
    lines = [_t(lang, "🎞 媒体队列", "🎞 Media queue")]
    for job_type in ("download", "transcode", "custom_emoji", "avatar"):
        entry = by_type.get(job_type)
        if not entry:
            continue
        statuses = entry.get("by_status", {})
        metrics = ""
        p50 = entry.get("p50_duration_ms")
        p95 = entry.get("p95_duration_ms")
        if p50 is not None:
            metrics = f" · P50 {int(p50)}ms · P95 {int(p95 or p50)}ms"
        lines.append(
            f"{_job_type_label(lang, job_type)}: "
            f"{_job_status_label(lang, 'pending')} {statuses.get('pending', 0)} · "
            f"{_job_status_label(lang, 'running')} {statuses.get('running', 0)} · "
            f"{_job_status_label(lang, 'failed')} {statuses.get('failed', 0)}{metrics}"
        )
    with session_scope() as db:
        rows = db.execute(select(Media.status, func.count()).group_by(Media.status)).all()
    if rows:
        lines.append("")
        lines.append(
            _t(lang, "媒体状态：", "Media status: ")
            + " · ".join(f"{status} {int(count)}" for status, count in rows)
        )
    return CommandResult("media", True, "\n".join(lines), keyboard=_nav_rows(lang, "media"))


def _stats_result(lang: str) -> CommandResult:
    from vaultpup.access import security
    from vaultpup.db.repository import archive_stats
    from vaultpup.sync import queue

    stats = archive_stats()
    job_stats = queue.stats()
    sec = security.summary()
    lines = [
        _t(lang, "📊 统计", "📊 Stats"),
        _t(
            lang,
            f"消息 {stats['messages']} · 来源 {stats['sources']} · 媒体 {stats['media']} · 回收站 {stats['trash']}",
            f"Messages {stats['messages']} · sources {stats['sources']} · media {stats['media']} · trash {stats['trash']}",
        ),
        _t(
            lang,
            f"任务 排队 {job_stats.get('pending', 0)} · 执行 {job_stats.get('running', 0)} · "
            f"失败 {job_stats.get('failed', 0)} · 完成 {job_stats.get('done', 0)}",
            f"Jobs pending {job_stats.get('pending', 0)} · running {job_stats.get('running', 0)} · "
            f"failed {job_stats.get('failed', 0)} · done {job_stats.get('done', 0)}",
        ),
        _t(
            lang,
            f"安全观察 来源 {sec['total_sources']} · 观察中 {sec['observed_sources']} · 风险 {sec['risk_sources']}",
            f"Security sources {sec['total_sources']} · observed {sec['observed_sources']} · risky {sec['risk_sources']}",
        ),
    ]
    return CommandResult("stats", True, "\n".join(lines), keyboard=_nav_rows(lang, "stats"))


def _backup_result(lang: str, action: str | None = None) -> CommandResult:
    if (action or "").strip().lower() in ("create", "start", "new"):
        text = _t(
            lang,
            "💾 创建备份？\n将在数据目录生成新的未加密备份归档。"
            "如需加密备份，请在网页「设置 → 存储备份」或 CLI 中配置口令。",
            "💾 Create a backup?\nA new unencrypted archive will be written to the data directory. "
            "For encrypted backups, use Web → Settings → Storage or the CLI with a passphrase.",
        )
        keyboard = [
            [
                (_t(lang, "✅ 创建", "✅ Create"), f"{BACKUP_PREFIX}confirm"),
                (_t(lang, "✕ 取消", "✕ Cancel"), f"{BACKUP_PREFIX}cancel"),
            ],
            *(_nav_rows(lang, "backup")),
        ]
        return CommandResult("backup", True, text, keyboard=keyboard)

    from vaultpup.settings.service import get_settings_service
    from vaultpup.web.system_routes import _backup_items

    svc = get_settings_service()
    items = _backup_items()
    total = sum(int(item.get("size", 0) or 0) for item in items)
    last = svc.get_state("last_backup_at")
    error = svc.get_state("last_backup_error")
    lines = [
        _t(lang, "💾 备份状态", "💾 Backup status"),
        _t(
            lang,
            f"备份数 {len(items)} · 总大小 {_format_bytes(total)}",
            f"Backups {len(items)} · total {_format_bytes(total)}",
        ),
        _t(
            lang,
            f"最近成功：{_date_from_iso(last) or '无'}",
            f"Last success: {_date_from_iso(last) or 'never'}",
        ),
    ]
    if error:
        lines.append(_t(lang, f"最近错误：{_short(error, 120)}", f"Last error: {_short(error, 120)}"))
    lines.append("")
    lines.append(
        _t(
            lang,
            "发送 /backup create 创建备份（需二次确认）；恢复/校验请在网页「设置 → 存储备份」操作。",
            "Send /backup create to create a backup (confirmation required); restore/verify in Web → Settings → Storage.",
        )
    )
    return CommandResult("backup", True, "\n".join(lines), keyboard=_nav_rows(lang, "backup"))


def _date_from_iso(value: str | None) -> str:
    if not value:
        return ""
    try:
        from datetime import datetime

        return _date(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return value


def _pending_summary(lang: str) -> CommandResult:
    rows = pending_mod.list_pending(limit=_MAX_ITEMS)
    if not rows:
        return CommandResult(
            "pending",
            True,
            _t(lang, "⏳ 暂无待审批。", "⏳ No pending requests."),
            keyboard=_nav_rows(lang, "pending"),
        )
    lines = [_t(lang, "⏳ 待审批：", "⏳ Pending:")]
    keyboard: list[list[tuple[str, str]]] = []
    for row in rows[:5]:
        lines.append(f"#{row.id} {_describe(row.kind, row.tg_id, row.username, row.title)}")
        keyboard.append([
            (_t(lang, f"✓ 允许 #{row.id}", f"✓ Allow #{row.id}"), f"{APPROVE_PREFIX}{row.id}"),
            (_t(lang, f"✕ 拒绝 #{row.id}", f"✕ Deny #{row.id}"), f"{DENY_PREFIX}{row.id}"),
        ])
    keyboard.extend(_nav_rows(lang, "pending"))
    return CommandResult("pending", True, "\n".join(lines), keyboard=keyboard)


def _rules_summary(lang: str) -> CommandResult:
    rows = pending_mod.list_rules()[:_MAX_ITEMS]
    if not rows:
        return CommandResult("rules", True, _t(lang, "暂无规则。", "No rules."))
    lines = [_t(lang, "规则：", "Rules:")]
    for row in rows:
        lines.append(
            f"#{row.id} {_action_label(lang, row.action)} {_scope_label(lang, row.scope)} "
            f"{_describe(row.kind, row.tg_id, row.username, row.title)}"
        )
    return CommandResult("rules", True, "\n".join(lines))


def _set_mode(mode: str | None, *, actor: str | None, lang: str) -> CommandResult:
    from vaultpup.settings.service import ACCESS_MODES, get_settings_service

    if mode not in ACCESS_MODES:
        return CommandResult(
            "mode", False,
            _t(lang, "用法：/mode personal|allowlist|open",
               "Usage: /mode personal|allowlist|open"),
        )
    get_settings_service().set_access_mode(mode)
    pending_mod.audit("access.mode", actor=actor, detail=mode)
    return CommandResult(
        "mode", True,
        _t(
            lang,
            f"访问模式已设为 {_mode_label(lang, mode)}（{mode}）。",
            f"Access mode set to {_mode_label(lang, mode)} ({mode}).",
        ),
        mode=mode,
    )


def execute_admin_command(
    text: str,
    *,
    actor: str | int | None = None,
    is_admin: bool = True,
    lang: str | None = None,
) -> CommandResult | None:
    """执行一条管理员命令；未识别命令返回 None。

    ``is_admin=False`` 时只返回拒绝结果，不产生任何规则/设置写入。
    """
    command = parse_admin_command(text)
    if command is None:
        return None

    if lang is None:
        from vaultpup.settings.service import get_settings_service

        lang = get_settings_service().get_language()
    actor_str = None if actor is None else str(actor)

    if not is_admin:
        return CommandResult(
            command.action,
            False,
            _t(lang, "仅管理员可执行该命令。", "This command is admin-only."),
        )

    if command.action in ("allow", "deny"):
        arg = (command.arg or "").strip()
        if not arg:
            return CommandResult(
                command.action,
                False,
                _t(lang, f"用法：/{command.action} <@user|chat_id|t.me链接>",
                   f"Usage: /{command.action} <@user|chat_id|t.me link>"),
            )
        return _apply_rule(command.action, arg, actor=actor_str, lang=lang)

    if command.action in ("menu",):
        return _menu_result(lang)

    if command.action == "help":
        return _help_result(lang, command.arg)

    if command.action == "status":
        return _status_result(lang)

    if command.action == "recent":
        try:
            limit = int((command.arg or "5").strip())
        except ValueError:
            limit = 5
        return _recent_result(lang, limit)

    if command.action == "find":
        query = (command.arg or "").strip()
        if not query:
            return CommandResult(
                "find",
                False,
                _t(lang, "用法：/find <关键词>", "Usage: /find <query>"),
                keyboard=[[(_t(lang, "菜单", "Menu"), "menu:menu")]],
            )
        return _find_result(lang, query)

    if command.action == "jobs":
        return _jobs_result(lang)

    if command.action == "stats":
        return _stats_result(lang)

    if command.action == "media":
        return _media_result(lang)

    if command.action == "security":
        return _security_result(lang)

    if command.action == "backup":
        return _backup_result(lang, command.arg)

    if command.action == "pending":
        return _pending_summary(lang)

    if command.action == "rules":
        return _rules_summary(lang)

    return _set_mode((command.arg or "").strip().lower() or None, actor=actor_str, lang=lang)
