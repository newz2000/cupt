"""End-to-end request counts at the mocked transport boundary."""

import json
from unittest.mock import patch

import pytest

from cupt.config import ConfigManager
from cupt.main import cli


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_fifty_rows_cost_one_request(flags, runner, mock_http):
    from requests import Response

    response = Response()
    response.status_code = 200
    response._content = json.dumps(
        {"tasks": [{"id": f"t{i}", "name": "Example"} for i in range(50)]}
    ).encode()
    with patch("requests.sessions.Session.request", return_value=response) as send:
        result = runner.invoke(cli, ["list", *flags])
    assert result.exit_code == 0, result.output
    assert send.call_count == 1
    if not flags:
        assert len(ConfigManager().load_task_cache()["tasks"]) == 50


def test_repeat_writes_still_verify(runner, mock_http):
    for expected in (6, 4):
        mock_http.calls.clear()
        result = runner.invoke(cli, ["move", "t1", "Review", "--note", "Ready"])
        assert result.exit_code == 0, result.output
        assert len(mock_http.calls) == expected
        assert [
            m.upper() for m, url, _ in mock_http.calls if url.endswith("/task/t1")
        ] == ["GET", "PUT", "GET"]
        assert "acted as Live (7)" in result.stderr


def test_repeated_note(runner, mock_http):
    for expected in (2, 1):
        mock_http.calls.clear()
        result = runner.invoke(cli, ["note", "t1", "hello"])
        assert result.exit_code == 0
        assert len(mock_http.calls) == expected


def test_usage_offline(runner):
    result = runner.invoke(cli, ["usage", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["today"] == 0


def test_lightweight_show_preserves_cached_notes(runner, mock_http):
    config = ConfigManager()
    comments = [{"comment_text": "cached"}]
    config.save_task_detail(
        "t1", {"task": {"id": "t1"}, "comments": comments, "cached_at": 123}
    )
    result = runner.invoke(cli, ["show", "t1", "--brief"])
    assert result.exit_code == 0, result.output
    assert "comments" not in json.loads(result.stdout)
    assert len(mock_http.calls) == 1
    assert config.load_task_detail("t1")["comments"] == comments
    assert config.load_task_detail("t1")["cached_at"] == 123
    assert runner.invoke(cli, ["show", "t1", "--notes"]).exit_code == 0
    assert config.load_task_detail("t1")["comments"] == []


def test_upload_accounting_and_attribution(runner, mock_http, tmp_path):
    file = tmp_path / "example.txt"
    file.write_text("text")
    result = runner.invoke(cli, ["--stats", "attach", "add", "t1", str(file)])
    assert result.exit_code == 0, result.output
    assert "acted as Live (7)" in result.stderr
    assert "2 API requests" in result.stderr
    assert mock_http.calls[-1][1].endswith("/task/t1/attachment")
    result = runner.invoke(cli, ["usage", "--json"])
    assert json.loads(result.stdout)["by_command"] == {"attach add": 2}


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_nonpositive_prefetch_cannot_trigger_bulk_requests(runner, mock_http, limit):
    result = runner.invoke(cli, ["prefetch", "-n", limit])
    assert result.exit_code == 2
    assert not mock_http.calls
