"""内容寻址去重：blobs/<sha256> 为唯一物理副本，其余引用以硬链接复用。"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def put_blob(tmp_path: Path, blobs_dir: Path, digest: str | None = None) -> tuple[str, Path]:
    """把临时文件放入内容寻址存储，返回 (sha256, blob_path)。已存在则删临时文件并复用。"""
    digest = digest or sha256_of(tmp_path)
    blobs_dir.mkdir(parents=True, exist_ok=True)
    target = blobs_dir / digest
    if target.exists():
        tmp_path.unlink(missing_ok=True)
        return digest, target
    try:
        os.replace(tmp_path, target)
    except OSError:
        # 跨设备：退化为硬链接/复制
        target.write_bytes(tmp_path.read_bytes())
        tmp_path.unlink(missing_ok=True)
    return digest, target


def link_into(src_blob: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return
    try:
        os.link(src_blob, dest)
    except OSError:
        dest.write_bytes(src_blob.read_bytes())
