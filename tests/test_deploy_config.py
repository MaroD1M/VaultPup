"""部署配置回归：日志转发到容器 stdout/stderr，兼容群晖 Container Manager。"""

from __future__ import annotations

import configparser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPERVISORD = ROOT / "deploy" / "supervisord.conf"
ENTRYPOINT = ROOT / "deploy" / "entrypoint.sh"


def _supervisord() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(SUPERVISORD.read_text(encoding="utf-8"))
    return parser


def test_log_tail_uses_dev_fd_not_stdout_symlinks():
    text = SUPERVISORD.read_text(encoding="utf-8")
    effective = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith((";", "#"))
    )
    log_tail = _supervisord()["program:log-tail"]

    assert log_tail["stdout_logfile"] == "/dev/fd/1"
    assert log_tail["stderr_logfile"] == "/dev/fd/2"
    assert log_tail["stdout_logfile_maxbytes"] == "0"
    assert log_tail["stderr_logfile_maxbytes"] == "0"
    assert "/dev/stdout" not in effective
    assert "/dev/stderr" not in effective


def test_log_tail_emits_recent_history_then_follows():
    log_tail = _supervisord()["program:log-tail"]
    command = " ".join(log_tail["command"].split())

    assert command.startswith("tail -n 50 -F")
    for path in (
        "/data/logs/uvicorn.log",
        "/data/logs/bot-api.log",
        "/data/logs/supervisord.log",
    ):
        assert path in command


def test_entrypoint_precreates_all_tail_targets():
    script = ENTRYPOINT.read_text(encoding="utf-8")

    for name in ("uvicorn.log", "bot-api.log", "supervisord.log"):
        assert name in script


def test_uvicorn_does_not_trust_wildcard_forwarded_headers():
    uvicorn = _supervisord()["program:uvicorn"]["command"]
    assert "--forwarded-allow-ips=*" not in uvicorn
    assert "--proxy-headers" in uvicorn
