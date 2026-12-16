from vaultpup.access.policy import decide


def test_admin_always_allowed():
    assert decide("personal", is_admin=True, rules=[], kind="user", tg_id=1) == "allow"


def test_personal_denies_unknown():
    assert decide("personal", is_admin=False, rules=[], kind="user", tg_id=1) == "deny"


def test_open_allows_unknown():
    assert decide("open", is_admin=False, rules=[], kind="user", tg_id=1) == "allow"


def test_allowlist_pending_then_allow():
    assert decide("allowlist", is_admin=False, rules=[], kind="channel", tg_id=9) == "pending"
    assert decide("allowlist", is_admin=False, rules=[("channel", 9, "allow")], kind="channel", tg_id=9) == "allow"


def test_explicit_deny_wins_over_allow():
    rules = [("user", 5, "allow"), ("user", 5, "deny")]
    assert decide("allowlist", is_admin=False, rules=rules, kind="user", tg_id=5) == "deny"


def test_allowlist_other_target_pending():
    rules = [("user", 5, "allow")]
    assert decide("allowlist", is_admin=False, rules=rules, kind="user", tg_id=6) == "pending"


def test_username_rule_matches_when_id_unknown():
    rules = [("channel", None, "TechNews", "allow")]
    assert decide(
        "allowlist", is_admin=False, rules=rules,
        kind="channel", tg_id=None, username="technews",
    ) == "allow"
    assert decide(
        "allowlist", is_admin=False, rules=rules,
        kind="channel", tg_id=None, username="other",
    ) == "pending"


def test_username_deny_wins():
    rules = [("user", None, "bad", "deny")]
    assert decide(
        "open", is_admin=False, rules=rules,
        kind="user", tg_id=None, username="bad",
    ) == "deny"


def test_allow_rule_only_effective_in_allowlist():
    rules = [("user", 5, "allow")]
    assert decide("personal", is_admin=False, rules=rules, kind="user", tg_id=5) == "deny"
    assert decide("open", is_admin=False, rules=rules, kind="user", tg_id=5) == "allow"
    assert decide("allowlist", is_admin=False, rules=rules, kind="user", tg_id=5) == "allow"


def test_deny_rule_effective_in_every_mode():
    rules = [("user", 5, "deny")]
    for mode in ("personal", "allowlist", "open"):
        assert decide(mode, is_admin=False, rules=rules, kind="user", tg_id=5) == "deny"
