from vaultpup.web.auth import hash_password, verify_password


def test_password_hash_verify():
    stored = hash_password("password123")
    assert stored.startswith("scrypt$")
    assert verify_password("password123", stored) is True
    assert verify_password("wrong", stored) is False


def test_verify_rejects_bad_format():
    assert verify_password("x", None) is False
    assert verify_password("x", "plaintext") is False
