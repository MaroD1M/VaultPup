"""R10 日志查看器筛选、脱敏与下载测试。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vaultpup.config import get_settings
from vaultpup.settings.service import get_settings_service
from vaultpup.web.auth import require_user
from vaultpup.web.system_routes import router


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_user] = lambda: "tester"
    return TestClient(app)


@pytest.fixture
def bot_log() -> None:
    directory = get_settings().data_dir / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bot-api.log").write_text(
        "\n".join(
            [
                "boot INFO started",
                "Error: api_hash=secret-value",
                "worker WARNING retry",
                "info again",
                "unrelated line",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    get_settings_service().set_secret("api_hash", "secret-value")


def test_logs_filter_keyword_level_and_counts(client: TestClient, bot_log: None):
    response = client.get(
        "/api/logs", params={"source": "bot-api", "lines": 200, "keyword": "API"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["matched"] == 1
    assert body["returned"] == 1
    assert body["truncated"] is False
    assert "***" in body["content"]
    assert "secret-value" not in body["content"]

    error = client.get(
        "/api/logs", params={"source": "bot-api", "lines": 200, "level": "ERROR"}
    )
    assert error.status_code == 200
    assert error.json()["matched"] == 1
    assert "Error:" in error.json()["content"]

    limited = client.get(
        "/api/logs",
        params={"source": "bot-api", "lines": 1, "keyword": "info"},
    )
    assert limited.status_code == 200
    limited_body = limited.json()
    assert limited_body["matched"] == 2
    assert limited_body["returned"] == 1
    assert limited_body["truncated"] is True
    assert limited_body["content"] == "info again"


def test_logs_reject_invalid_parameters(client: TestClient, bot_log: None):
    for lines in (0, -1, 2001):
        response = client.get(
            "/api/logs", params={"source": "bot-api", "lines": lines}
        )
        assert response.status_code == 400
    assert (
        client.get("/api/logs", params={"source": "unknown"}).status_code == 400
    )
    assert (
        client.get(
            "/api/logs", params={"source": "bot-api", "level": "debug"}
        ).status_code
        == 400
    )
    assert (
        client.get("/api/logs", params={"source": "bot-api", "lines": "abc"}).status_code
        == 422
    )


def test_logs_download_filters_redacts_and_names_file(
    client: TestClient, bot_log: None
):
    response = client.get(
        "/api/logs/download",
        params={
            "source": "bot-api",
            "lines": 200,
            "keyword": "api_hash",
            "level": "error",
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    filename = disposition.split("filename=", 1)[1].strip('"')
    assert filename.startswith("vaultpup-bot-api-")
    assert filename.endswith(".log")
    assert "/" not in filename and "\\" not in filename and ".." not in filename
    assert "Error:" in response.text
    assert "***" in response.text
    assert "secret-value" not in response.text

    invalid = client.get(
        "/api/logs/download", params={"source": "unknown"}
    )
    assert invalid.status_code == 400
    invalid_lines = client.get(
        "/api/logs/download", params={"source": "bot-api", "lines": 2001}
    )
    assert invalid_lines.status_code == 400


def test_logs_reads_only_tail_and_reports_truncation(client: TestClient):
    directory = get_settings().data_dir / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "uvicorn.log"
    filler = "\n".join(f"old line {index:05d}" for index in range(6000))
    path.write_text(f"{filler}\nTAIL-MARKER\n", encoding="utf-8")

    response = client.get(
        "/api/logs", params={"source": "uvicorn", "lines": 2000}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["truncated"] is True
    assert "TAIL-MARKER" in body["content"]
    assert "old line 00000" not in body["content"]
    assert body["returned"] <= 2000
