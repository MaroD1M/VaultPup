"""Web 登录用户与资料存储。

当前产品仍是单管理员模式：`users` 表通常只有一行，但保留 id / 会话版本，
方便后续多用户扩展与密码变更后的会话失效。
"""

from __future__ import annotations

from sqlalchemy import select

from vaultpup.db.models import User
from vaultpup.db.session import session_scope


def get_primary() -> User | None:
    with session_scope() as db:
        return db.scalar(select(User).order_by(User.id).limit(1))


def get_by_username(username: str) -> User | None:
    with session_scope() as db:
        return db.scalar(select(User).where(User.username == username).limit(1))


def ensure_admin(username: str, password_hash: str) -> User:
    """创建首个管理员；已存在时返回现有用户，不覆盖密码。"""
    with session_scope() as db:
        user = db.scalar(select(User).order_by(User.id).limit(1))
        if user is None:
            user = User(
                username=username,
                display_name=username,
                password_hash=password_hash,
                is_admin=True,
            )
            db.add(user)
            db.flush()
        return user


def upsert_admin(username: str, password_hash: str) -> User:
    """设置/替换管理员账号；用于首启引导与环境变量导入。"""
    with session_scope() as db:
        user = db.scalar(select(User).order_by(User.id).limit(1))
        if user is None:
            user = User(
                username=username,
                display_name=username,
                password_hash=password_hash,
                is_admin=True,
            )
            db.add(user)
        else:
            user.username = username
            if not user.display_name:
                user.display_name = username
            user.password_hash = password_hash
            user.session_version = (user.session_version or 0) + 1
        db.flush()
        return user


def update_profile(
    user_id: int,
    *,
    username: str,
    display_name: str | None,
    bump_session: bool = False,
) -> User:
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise LookupError("user not found")
        user.username = username
        user.display_name = display_name or None
        if bump_session:
            # 登录名变化会使旧 Cookie 失效，当前请求会换发新 Cookie。
            user.session_version = (user.session_version or 0) + 1
        db.flush()
        return user


def bump_session_version(username: str) -> bool:
    with session_scope() as db:
        user = db.scalar(select(User).where(User.username == username).limit(1))
        if user is None:
            return False
        user.session_version = int(user.session_version or 0) + 1
        return True


def update_password(user_id: int, password_hash: str) -> User:
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise LookupError("user not found")
        user.password_hash = password_hash
        user.session_version = (user.session_version or 0) + 1
        db.flush()
        return user


def update_avatar(user_id: int, avatar_path: str | None) -> User:
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise LookupError("user not found")
        user.avatar_path = avatar_path
        user.avatar_version = (user.avatar_version or 0) + 1
        db.flush()
        return user


def session_version_for(username: str) -> int | None:
    user = get_by_username(username)
    return None if user is None else int(user.session_version or 0)


def avatar_url(user: User) -> str | None:
    if not user.avatar_path:
        return None
    return f"/api/me/avatar?v={int(user.avatar_version or 0)}"


def profile_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "avatar_url": avatar_url(user),
        "avatar_version": int(user.avatar_version or 0),
        "is_admin": bool(user.is_admin),
    }
