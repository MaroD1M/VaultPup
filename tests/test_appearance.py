"""跨设备外观设置 API。"""

from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from vaultpup.config import get_settings
from vaultpup.web.appearance_routes import router as appearance_router
from vaultpup.web.auth import require_user


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(appearance_router)
    app.dependency_overrides[require_user] = lambda: "admin"
    return TestClient(app)


def _png() -> bytes:
    image = Image.new("RGB", (160, 90), (70, 110, 160))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def test_appearance_defaults_and_options():
    client = _client()
    initial = client.get("/api/appearance")
    assert initial.status_code == 200
    assert initial.json()["configured"] is False

    updated = client.put(
        "/api/appearance",
        json={
            "wallpaper": "custom",
            "accent": "teal",
            "density": "compact",
            "blur": 12,
            "opacity": 60,
            "dim": 35,
            "fit": "contain",
            "custom_url": "https://example.com/wallpaper.jpg",
        },
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()
    assert data["configured"] is True
    assert data["wallpaper"] == "custom"
    assert data["accent"] == "teal"
    assert data["custom_url"] == "https://example.com/wallpaper.jpg"

    invalid = client.put("/api/appearance", json={"blur": 100})
    assert invalid.status_code == 400


def test_upload_wallpaper_is_served_and_kept_in_library():
    client = _client()
    uploaded = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("wallpaper.png", _png(), "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    data = uploaded.json()
    assert data["wallpaper"] == "custom"
    assert data["custom_url"].startswith("/api/appearance/wallpaper?v=")
    wallpaper_id = data["wallpaper_id"]
    assert len(wallpaper_id) == 32

    served = client.get(data["custom_url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert served.content.startswith(b"\x89PNG")

    library_file = (
        Path(get_settings().data_dir) / "profile" / "wallpapers" / f"{wallpaper_id}.png"
    )
    assert library_file.is_file()

    listed = client.get("/api/appearance/wallpapers")
    assert listed.status_code == 200
    body = listed.json()
    assert body["active_id"] == wallpaper_id
    assert [item["id"] for item in body["items"]] == [wallpaper_id]
    assert body["items"][0]["active"] is True
    assert client.get(body["items"][0]["url"]).content.startswith(b"\x89PNG")

    cleared = client.put("/api/appearance", json={"custom_url": "", "wallpaper": "grid"})
    assert cleared.status_code == 200
    assert cleared.json()["custom_url"] == ""
    assert library_file.is_file()
    assert client.get("/api/appearance/wallpaper").status_code == 404
    assert client.get("/api/appearance/wallpapers").json()["active_id"] is None


def test_wallpaper_library_upload_select_delete_and_dedup():
    client = _client()
    first_bytes = _png()
    second_image = Image.new("RGB", (160, 90), (180, 90, 70))
    second_buffer = io.BytesIO()
    second_image.save(second_buffer, "PNG")
    second_bytes = second_buffer.getvalue()

    first = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("one.png", first_bytes, "image/png")},
    ).json()
    second = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("two.png", second_bytes, "image/png")},
    ).json()
    assert first["wallpaper_id"] != second["wallpaper_id"]

    duplicate = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("three.png", first_bytes, "image/png")},
    ).json()
    assert duplicate["wallpaper_id"] == first["wallpaper_id"]
    items = client.get("/api/appearance/wallpapers").json()["items"]
    assert {item["id"] for item in items} == {
        first["wallpaper_id"],
        second["wallpaper_id"],
    }

    selected = client.post(f"/api/appearance/wallpapers/{first['wallpaper_id']}/select")
    assert selected.status_code == 200
    assert selected.json()["wallpaper_id"] == first["wallpaper_id"]
    assert selected.json()["wallpaper"] == "custom"
    assert selected.json()["custom_url"].startswith("/api/appearance/wallpaper?v=")
    assert client.get(selected.json()["custom_url"]).content.startswith(b"\x89PNG")

    deleted = client.delete(f"/api/appearance/wallpapers/{first['wallpaper_id']}")
    assert deleted.status_code == 200
    assert deleted.json()["ok"] is True
    assert deleted.json()["wallpaper"] == "grid"
    assert deleted.json()["custom_url"] == ""
    remaining = client.get("/api/appearance/wallpapers").json()["items"]
    assert [item["id"] for item in remaining] == [second["wallpaper_id"]]
    assert (
        client.delete(f"/api/appearance/wallpapers/{first['wallpaper_id']}").status_code
        == 404
    )
    assert client.post("/api/appearance/wallpapers/not-an-id/select").status_code == 404


def test_legacy_wallpaper_is_migrated_to_library():
    legacy_dir = Path(get_settings().data_dir) / "profile" / "wallpaper"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy = legacy_dir / "wallpaper.png"
    legacy.write_bytes(_png())

    client = _client()
    state = client.get("/api/appearance").json()
    assert state["wallpaper_id"]
    assert state["custom_url"].startswith("/api/appearance/wallpaper?v=")
    assert not legacy.exists()
    library_file = (
        Path(get_settings().data_dir)
        / "profile"
        / "wallpapers"
        / f"{state['wallpaper_id']}.png"
    )
    assert library_file.is_file()


def test_upload_rejects_invalid_and_oversized_files():
    client = _client()
    bad = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("wallpaper.txt", b"not an image", "text/plain")},
    )
    assert bad.status_code == 400
    too_big = client.put(
        "/api/appearance/wallpaper",
        files={"file": ("wallpaper.png", b"0" * (int(1.5 * 1024 * 1024) + 1), "image/png")},
    )
    assert too_big.status_code == 413
