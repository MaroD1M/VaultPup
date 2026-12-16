"""HEIC 缩略图：安装 pillow-heif 时验证 image_thumb 输出 WebP。"""

from __future__ import annotations

from pathlib import Path

import pytest


def _size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def test_heic_image_thumb_outputs_webp(tmp_path: Path) -> None:
    pytest.importorskip("pillow_heif")

    from PIL import Image

    from vaultpup.media import thumbs

    assert thumbs.HEIF_AVAILABLE is True

    src = tmp_path / "sample.heic"
    Image.new("RGB", (640, 480), (120, 30, 200)).save(src)

    dest = tmp_path / "thumbs" / "sample.webp"
    out = thumbs.image_thumb(src, dest, max_px=128)

    assert out == dest
    assert out.is_file()
    with Image.open(out) as image:
        assert image.format == "WEBP"
        assert max(image.size) <= 128
    assert _size(out) == (128, 96)
