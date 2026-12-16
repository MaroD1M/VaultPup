from __future__ import annotations

from vaultpup.web.routes import _safe_download_name


def test_safe_download_name_prefers_original_and_strips_paths():
    assert _safe_download_name(7, "report final.pdf", "application/pdf") == "report final.pdf"
    assert _safe_download_name(7, "../../etc/passwd", "application/pdf") == "passwd"
    assert _safe_download_name(7, "line\nbreak.txt", "text/plain") == "linebreak.txt"


def test_safe_download_name_generates_extension_from_mime():
    assert _safe_download_name(9, None, "image/jpeg") == "vaultpup-9.jpg"
    assert _safe_download_name(9, "", "video/webm") == "vaultpup-9.webm"
    assert _safe_download_name(9, None, "application/octet-stream") == "vaultpup-9"
    assert _safe_download_name(9, None, "application/octet-stream", "photo") == "vaultpup-9.jpg"
    assert _safe_download_name(9, None, None, "sticker", "tgs") == "vaultpup-9.tgs"
