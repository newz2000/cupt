"""The CLI reports actual attempts without storing arguments or secrets."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from unittest.mock import Mock

from requests import Response

from cupt.config import cupt_home
from cupt.main import cli
from cupt.usage import _record, _summary


def test_costs_and_privacy(runner, mock_http):
    for args, count in [
        (["list", "--json"], 1),
        (["prefetch", "-n", "1"], 3),
        (["tag", "add", "t1", "private-tag"], 2),
    ]:
        result = runner.invoke(cli, ["--stats", *args])
        assert result.exit_code == 0, result.output
        assert f"{count} API request" in result.stderr
        if "--json" in args:
            assert json.loads(result.stdout)[0]["id"] == "t1"
    result = runner.invoke(cli, ["--stats", "usage", "--json"])
    assert "0 API requests" in result.stderr
    assert json.loads(result.stdout) == {
        "profile": str(cupt_home()),
        "today": 6,
        "last_hour": 6,
        "last_minute": 6,
        "by_command": {"list": 1, "prefetch": 3, "tag add": 2},
    }
    assert len(mock_http.calls) == 6
    path = cupt_home() / "usage.sqlite3"
    assert path.stat().st_mode & 0o777 == 0o600
    for secret in (b"pk_test", b"private-tag", b"Example", b"/task/"):
        assert secret not in path.read_bytes()
    text = runner.invoke(cli, ["usage"])
    assert "Today: 6" in text.stdout and "tag add" in text.stdout


def test_windows_retention_and_isolation(tmp_path, monkeypatch):
    now = int(datetime(2026, 6, 4, 0, 10).timestamp())
    for age in [172801, 3600, 3599, 60, 59, 0, 0]:
        monkeypatch.setattr("cupt.usage.time", lambda: now - age)
        _record(tmp_path, "list")
    assert _summary(tmp_path) == dict(
        today=4, last_hour=5, last_minute=3, by_command={"list": 4}
    )
    with closing(sqlite3.connect(tmp_path / "usage.sqlite3")) as db:
        assert db.execute("SELECT SUM(attempts) FROM usage").fetchone() == (6,)
    assert _summary(tmp_path / "different")["today"] == 0


def test_retry_on_server_failure_counts_every_attempt(runner, mock_http, monkeypatch):
    failure = Response()
    failure.status_code = 503
    failure._content = b"{}"
    monkeypatch.setattr("requests.sessions.Session.request", Mock(return_value=failure))
    monkeypatch.setattr("cupt.api.sleep", lambda seconds: None)
    result = runner.invoke(cli, ["--stats", "list", "--json"])
    assert result.exit_code != 0
    assert result.stdout == "" and "4 API requests" in result.stderr
    assert _summary(cupt_home())["by_command"] == {"list": 4}


def test_history_unavailable_does_not_fail_remote_operation(runner, mock_http):
    (cupt_home() / "usage.sqlite3").write_bytes(b"corrupt")
    result = runner.invoke(cli, ["--stats", "list", "--json"])
    assert result.exit_code == 0 and "1 API request" in result.stderr
    result = runner.invoke(cli, ["usage", "--json"])
    assert (
        result.exit_code != 0 and not result.stdout and "Cannot read" in result.stderr
    )
