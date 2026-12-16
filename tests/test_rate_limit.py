"""入库限流：滑动窗口行为、注入时钟与设置读写。"""

from __future__ import annotations

from vaultpup.access.rate_limit import RateLimiter, rate_limit_key
from vaultpup.settings.service import get_settings_service


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_allows_n_then_rejects_within_window():
    clock = Clock()
    limiter = RateLimiter(clock=clock)
    assert [limiter.allow("user:1", 3) for _ in range(3)] == [True, True, True]
    assert limiter.allow("user:1", 3) is False
    clock.now = 59.9
    assert limiter.allow("user:1", 3) is False


def test_window_rolls_and_recovers():
    clock = Clock()
    limiter = RateLimiter(clock=clock)
    assert limiter.allow("k", 2) is True
    assert limiter.allow("k", 2) is True
    clock.now = 61.0
    assert limiter.allow("k", 2) is True
    assert limiter.allow("k", 2) is True
    assert limiter.allow("k", 2) is False


def test_partial_window_rollover():
    clock = Clock()
    limiter = RateLimiter(clock=clock)
    assert limiter.allow("k", 2) is True
    clock.now = 30.0
    assert limiter.allow("k", 2) is True
    assert limiter.allow("k", 2) is False
    clock.now = 61.0
    assert limiter.allow("k", 2) is True
    assert limiter.allow("k", 2) is False


def test_keys_are_independent_and_reset_works():
    clock = Clock()
    limiter = RateLimiter(clock=clock)
    assert limiter.allow("a", 1) is True
    assert limiter.allow("b", 1) is True
    assert limiter.allow("a", 1) is False
    limiter.reset("a")
    assert limiter.allow("a", 1) is True
    limiter.clear()
    assert limiter.allow("a", 1) is True


def test_rate_limit_key_by_source():
    assert rate_limit_key("user", 5, 9) == "user:5"
    assert rate_limit_key("user", None, 9) == "user:9"
    assert rate_limit_key("channel", 100, 9) == "channel:100"
    assert rate_limit_key("group", -50, 9) == "group:-50"


def test_settings_rate_limit_read_write_and_validation():
    svc = get_settings_service()
    assert svc.get_ingest_rate_per_min() == 30
    svc.set_ingest_rate_per_min(120)
    assert svc.get_ingest_rate_per_min() == 120
    assert svc.masked_settings()["ingest_rate_per_min"] == 120

    svc.set_plain("ingest_rate_per_min", "not-a-number")
    assert svc.get_ingest_rate_per_min() == 30
    svc.set_plain("ingest_rate_per_min", "0")
    assert svc.get_ingest_rate_per_min() == 30


def test_limiter_bounds_keys_and_prunes_expired():
    clock = Clock()
    limiter = RateLimiter(clock=clock, max_keys=4)
    for index in range(4):
        assert limiter.allow(f"k{index}", 1) is True
    assert len(limiter._events) == 4
    # 容量满且无过期项时拒绝新 key，而不是淘汰活跃限流状态。
    assert limiter.allow("k4", 1) is False
    assert limiter.allow("k0", 1) is False
    clock.now = 120.0
    assert limiter.allow("fresh", 1) is True
    assert len(limiter._events) <= 4
