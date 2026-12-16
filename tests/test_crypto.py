from vaultpup.settings.crypto import CryptoBox


def test_encrypt_decrypt_roundtrip(tmp_path):
    box = CryptoBox(tmp_path / "encryption.key")
    token = box.encrypt("super-secret")
    assert token != b"super-secret"
    assert box.decrypt(token) == "super-secret"
    assert (tmp_path / "encryption.key").exists()


def test_key_persists_roundtrip(tmp_path):
    path = tmp_path / "encryption.key"
    token = CryptoBox(path).encrypt("v1")
    # 新实例读取同一密钥仍可解密
    assert CryptoBox(path).decrypt(token) == "v1"
