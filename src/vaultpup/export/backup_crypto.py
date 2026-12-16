"""流式 AES-GCM 加密 .tar.gz 备份。

文件布局::

    magic(8) | version(1) | iterations(4) | chunk_size(4)
    | salt_len(1) | salt | nonce_len(1) | nonce_base | key_check(16)
    | frame*

每个 frame 为 ``type(1) | length(4) | ciphertext``。``type=1`` 为数据块，
``type=0`` 为已认证的结束标记；任何截断或篡改都会在结束标记处被发现。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"TGVBAK01"
VERSION = 1
DEFAULT_ITERATIONS = 300_000
DEFAULT_CHUNK_SIZE = 1024 * 1024
SALT_SIZE = 16
NONCE_BASE_SIZE = 8
KEY_CHECK_SIZE = 16
KEY_SIZE = 32
MIN_ITERATIONS = 1_000
MAX_ITERATIONS = 10_000_000
MIN_CHUNK_SIZE = 1024
MAX_CHUNK_SIZE = 64 * 1024 * 1024

_FRAME_DATA = 1
_FRAME_END = 0
_KEY_CHECK_LABEL = b"vaultpup-backup-keycheck"


class BackupCryptoError(RuntimeError):
    """加密/解密备份失败（密码错误、格式无效或数据损坏）。"""


def is_encrypted_archive(path: Path) -> bool:
    try:
        with Path(path).open("rb") as fh:
            return fh.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def _derive_key(passphrase: str, salt: bytes, iterations: int) -> bytes:
    if not isinstance(passphrase, str) or not passphrase:
        raise BackupCryptoError("加密备份需要非空密码")
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=KEY_SIZE
    )


def _key_check(key: bytes, prefix: bytes) -> bytes:
    return hmac.new(key, _KEY_CHECK_LABEL + prefix, hashlib.sha256).digest()[:KEY_CHECK_SIZE]


def _nonce(base: bytes, index: int) -> bytes:
    return base + struct.pack(">I", index)


def _aad(header: bytes, index: int, frame_type: int) -> bytes:
    return header + struct.pack(">IB", index, frame_type)


def _write_header(
    fh,
    *,
    salt: bytes,
    nonce_base: bytes,
    iterations: int,
    chunk_size: int,
    key: bytes,
) -> bytes:
    prefix = b"".join(
        (
            MAGIC,
            bytes((VERSION,)),
            struct.pack(">I", iterations),
            struct.pack(">I", chunk_size),
            bytes((len(salt),)),
            salt,
            bytes((len(nonce_base),)),
            nonce_base,
        )
    )
    header = prefix + _key_check(key, prefix)
    fh.write(header)
    return header


def _read_header(fh) -> tuple[bytes, bytes, bytes, bytes, int, int]:
    fixed = fh.read(len(MAGIC) + 1 + 4 + 4)
    if len(fixed) != len(MAGIC) + 9:
        raise BackupCryptoError("加密备份头部不完整")
    if fixed[: len(MAGIC)] != MAGIC:
        raise BackupCryptoError("不是有效的加密备份归档")
    version = fixed[len(MAGIC)]
    if version != VERSION:
        raise BackupCryptoError(f"不支持的加密备份版本: {version}")
    iterations, chunk_size = struct.unpack(">II", fixed[len(MAGIC) + 1 :])

    salt_len_raw = fh.read(1)
    if len(salt_len_raw) != 1:
        raise BackupCryptoError("加密备份头部不完整")
    salt_len = salt_len_raw[0]
    if salt_len < 8 or salt_len > 64:
        raise BackupCryptoError("加密备份头部无效（salt）")
    salt = fh.read(salt_len)
    if len(salt) != salt_len:
        raise BackupCryptoError("加密备份头部不完整")

    nonce_len_raw = fh.read(1)
    if len(nonce_len_raw) != 1:
        raise BackupCryptoError("加密备份头部不完整")
    nonce_len = nonce_len_raw[0]
    if nonce_len < 8 or nonce_len > 12:
        raise BackupCryptoError("加密备份头部无效（nonce）")
    nonce_base = fh.read(nonce_len)
    if len(nonce_base) != nonce_len:
        raise BackupCryptoError("加密备份头部不完整")

    key_check = fh.read(KEY_CHECK_SIZE)
    if len(key_check) != KEY_CHECK_SIZE:
        raise BackupCryptoError("加密备份头部不完整")

    if iterations < MIN_ITERATIONS or iterations > MAX_ITERATIONS:
        raise BackupCryptoError("加密备份头部无效（KDF 参数）")
    if chunk_size < MIN_CHUNK_SIZE or chunk_size > MAX_CHUNK_SIZE:
        raise BackupCryptoError("加密备份头部无效（分块大小）")

    prefix = fixed + salt_len_raw + salt + nonce_len_raw + nonce_base
    return prefix, key_check, salt, nonce_base, iterations, chunk_size


def encrypt_archive(
    source: Path,
    dest: Path,
    passphrase: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> Path:
    source = Path(source)
    dest = Path(dest)
    if not source.is_file():
        raise BackupCryptoError(f"待加密文件不存在: {source}")
    if not passphrase:
        raise BackupCryptoError("加密备份需要非空密码")
    if chunk_size < MIN_CHUNK_SIZE or chunk_size > MAX_CHUNK_SIZE:
        raise BackupCryptoError("分块大小超出允许范围")

    salt = os.urandom(SALT_SIZE)
    nonce_base = os.urandom(NONCE_BASE_SIZE)
    key = _derive_key(passphrase, salt, iterations)
    aes = AESGCM(key)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.encrypting-{os.getpid()}")
    tmp.unlink(missing_ok=True)
    try:
        tmp_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(tmp_fd)
        with source.open("rb") as fin, tmp.open("wb") as fout:
            header = _write_header(
                fout,
                salt=salt,
                nonce_base=nonce_base,
                iterations=iterations,
                chunk_size=chunk_size,
                key=key,
            )
            index = 0
            while True:
                chunk = fin.read(chunk_size)
                if not chunk:
                    break
                ciphertext = aes.encrypt(
                    _nonce(nonce_base, index), chunk, _aad(header, index, _FRAME_DATA)
                )
                fout.write(bytes((_FRAME_DATA,)))
                fout.write(struct.pack(">I", len(ciphertext)))
                fout.write(ciphertext)
                index += 1
            end = aes.encrypt(
                _nonce(nonce_base, index), b"", _aad(header, index, _FRAME_END)
            )
            fout.write(bytes((_FRAME_END,)))
            fout.write(struct.pack(">I", len(end)))
            fout.write(end)
            fout.flush()
            os.fsync(fout.fileno())
        os.replace(tmp, dest)
    except BackupCryptoError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise BackupCryptoError(f"加密备份失败: {exc}") from exc
    return dest


def decrypt_archive(source: Path, dest: Path, passphrase: str) -> Path:
    source = Path(source)
    dest = Path(dest)
    if not source.is_file():
        raise BackupCryptoError(f"加密备份不存在: {source}")
    if not passphrase:
        raise BackupCryptoError("该备份已加密，需要密码")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.decrypting-{os.getpid()}")
    tmp.unlink(missing_ok=True)
    try:
        tmp_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(tmp_fd)
        with source.open("rb") as fin:
            prefix, key_check, salt, nonce_base, iterations, chunk_size = _read_header(fin)
            key = _derive_key(passphrase, salt, iterations)
            if not hmac.compare_digest(key_check, _key_check(key, prefix)):
                raise BackupCryptoError("备份密码错误")
            header = prefix + key_check
            aes = AESGCM(key)
            index = 0
            with tmp.open("wb") as fout:
                while True:
                    head = fin.read(5)
                    if not head:
                        raise BackupCryptoError("加密备份已损坏（缺少结束标记）")
                    if len(head) != 5:
                        raise BackupCryptoError("加密备份已损坏（帧头不完整）")
                    frame_type = head[0]
                    length = struct.unpack(">I", head[1:])[0]
                    if length > chunk_size + 16:
                        raise BackupCryptoError("加密备份已损坏（帧长度异常）")
                    ciphertext = fin.read(length)
                    if len(ciphertext) != length:
                        raise BackupCryptoError("加密备份已损坏（帧数据不完整）")
                    if frame_type == _FRAME_END:
                        try:
                            plain = aes.decrypt(
                                _nonce(nonce_base, index),
                                ciphertext,
                                _aad(header, index, _FRAME_END),
                            )
                        except InvalidTag as exc:
                            raise BackupCryptoError(
                                "加密备份已损坏（结束标记校验失败）"
                            ) from exc
                        if plain:
                            raise BackupCryptoError("加密备份已损坏（结束标记无效）")
                        if fin.read(1):
                            raise BackupCryptoError("加密备份包含多余数据")
                        break
                    if frame_type != _FRAME_DATA:
                        raise BackupCryptoError("加密备份格式无效（未知帧类型）")
                    try:
                        plain = aes.decrypt(
                            _nonce(nonce_base, index),
                            ciphertext,
                            _aad(header, index, _FRAME_DATA),
                        )
                    except InvalidTag as exc:
                        raise BackupCryptoError("加密备份已损坏（数据校验失败）") from exc
                    fout.write(plain)
                    index += 1
                fout.flush()
                os.fsync(fout.fileno())
        os.replace(tmp, dest)
    except BackupCryptoError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise BackupCryptoError(f"解密备份失败: {exc}") from exc
    return dest
