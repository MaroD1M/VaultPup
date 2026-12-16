"""入库限流：按来源的滑动窗口计数器。

纯内存、可注入时钟，便于单元测试；进程重启后计数自然清零。
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


def rate_limit_key(kind: str, tg_id: int | None, sender_id: int | None) -> str:
    """用户按发送者计数，频道/群组按聊天计数。"""
    if kind == "user":
        ident = tg_id if tg_id is not None else sender_id
        return f"user:{ident}"
    return f"{kind}:{tg_id}"


class RateLimiter:
    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        *,
        max_keys: int = 4096,
    ) -> None:
        self._clock = clock or time.monotonic
        self._events: dict[str, deque[float]] = {}
        self._windows: dict[str, float] = {}
        self._max_keys = max(1, int(max_keys))
        self._ops = 0

    def _prune(self, now: float, default_window: float | None = None) -> None:
        for key in list(self._events):
            window = self._windows.get(key, default_window or 60.0)
            cutoff = now - window
            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()
            if not events:
                del self._events[key]
                self._windows.pop(key, None)

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        """窗口内未达上限则记一次并返回 True，否则返回 False。"""
        if limit <= 0:
            return False
        now = self._clock()
        self._ops += 1
        if self._ops % 128 == 0:
            self._prune(now, window)
        events = self._events.get(key)
        if events is None:
            if len(self._events) >= self._max_keys:
                self._prune(now, window)
            if len(self._events) >= self._max_keys:
                # 容量已满且没有过期项：拒绝新 key，避免淘汰活跃限流状态。
                return False
            events = deque()
            self._events[key] = events
            self._windows[key] = window
        cutoff = now - window
        while events and events[0] <= cutoff:
            events.popleft()
        if len(events) >= limit:
            return False
        events.append(now)
        return True

    def check(self, key: str, limit: int, window: float = 60.0) -> bool:
        return self.allow(key, limit, window)

    def is_allowed(self, key: str, limit: int, window: float = 60.0) -> bool:
        return self.allow(key, limit, window)

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._events.clear()
            self._windows.clear()
        else:
            self._events.pop(key, None)
            self._windows.pop(key, None)

    def clear(self) -> None:
        self._events.clear()
        self._windows.clear()
