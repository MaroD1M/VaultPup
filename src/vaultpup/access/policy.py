"""访问策略：决定某来源（用户/频道/群组）能否归档。

判定优先级：管理员 > 显式 deny > 模式(open/personal) > 白名单 allow > pending。
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import select

from vaultpup.db.models import AccessRule
from vaultpup.db.session import session_scope

Decision = Literal["allow", "deny", "pending"]

# (kind, tg_id, action) 或 (kind, tg_id, username, action)
RuleTuple = tuple


def _match(
    kind: str,
    tg_id: int | None,
    username: str | None,
    rule: RuleTuple,
) -> str | None:
    if len(rule) == 4:
        r_kind, r_id, r_username, action = rule
    else:
        r_kind, r_id, action = rule  # type: ignore[misc]
        r_username = None
    if r_kind != kind:
        return None
    if r_id is not None and tg_id is not None and r_id == tg_id:
        return action
    if r_id is None and r_username and username and r_username.lower() == username.lower():
        return action
    return None


def decide(
    mode: str,
    *,
    is_admin: bool,
    rules: list[RuleTuple],
    kind: str,
    tg_id: int | None,
    username: str | None = None,
) -> Decision:
    if is_admin:
        return "allow"

    matched = {
        action
        for rule in rules
        if (action := _match(kind, tg_id, username, rule)) is not None
    }
    if "deny" in matched:
        return "deny"
    if mode == "open":
        return "allow"
    if mode == "personal":
        return "deny"
    # allowlist
    if "allow" in matched:
        return "allow"
    return "pending"


class AccessService:
    def __init__(self) -> None:
        from vaultpup.settings.service import get_settings_service

        self._settings = get_settings_service()

    def _rules(self) -> list[RuleTuple]:
        with session_scope() as db:
            rows = db.scalars(select(AccessRule)).all()
            return [(r.kind, r.tg_id, r.username, r.action) for r in rows]

    def evaluate(
        self,
        kind: str,
        tg_id: int | None,
        *,
        is_admin: bool = False,
        username: str | None = None,
    ) -> Decision:
        return decide(
            self._settings.get_access_mode(),
            is_admin=is_admin,
            rules=self._rules(),
            kind=kind,
            tg_id=tg_id,
            username=username,
        )
