"""Simulate quota windows, HTTP failures and independent command processes."""

import subprocess
import sys
from email.utils import formatdate
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from cupt.api import ClickUpClient
from cupt.exceptions import APIError
from cupt.rate_limit import RateLimiter


@pytest.fixture
def clock(monkeypatch):
    now = [1_800_000_000.0]
    waits = []

    def advance(seconds):
        assert seconds > 0 and len(waits) < 10
        waits.append(seconds)
        now[0] += seconds

    monkeypatch.setattr("cupt.rate_limit.time", lambda: now[0])
    monkeypatch.setattr("cupt.rate_limit.sleep", advance)
    monkeypatch.setattr("cupt.api.sleep", advance)
    return waits


def response(status, **headers):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers)
    result._content = b"{}"
    return result


def test_shared_window_across_processes(clock):
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import cupt.rate_limit as r; r.time=lambda:1800000000; "
            "a=r.RateLimiter(); a.share('one'); a.wait(); "
            "a.observe(429,{'Retry-After':'9'})",
        ],
        check=True,
    )
    limiter = RateLimiter()
    limiter.share("two")
    limiter.wait()
    assert not clock
    limiter.share("one")
    limiter.wait()
    assert clock == [9]
    assert (Path.home() / ".cupt" / "limits.sqlite3").is_file()
    assert not (Path.home() / ".cache" / "cupt").exists()


def test_spread_tail_and_ignore_late_responses(clock):
    limiter = RateLimiter()
    limiter.share("one")
    limiter.wait()
    limiter.observe(
        200,
        {
            "X-RateLimit-Limit": "20",
            "X-RateLimit-Remaining": "2",
            "X-RateLimit-Reset": "1800000030",
        },
    )
    limiter.observe(200, {"X-RateLimit-Remaining": "15"})
    for _ in range(3):
        limiter.wait()
    assert clock == [10, 10, 10]


def test_without_reset_or_storage(clock, monkeypatch):
    client = RateLimiter()
    client.observe(200, {"X-RateLimit-Remaining": "0"})
    client.wait()
    assert clock == [60]
    monkeypatch.setattr("cupt.rate_limit.transaction", Mock(side_effect=OSError))
    client.share("other")
    client.observe(429, {"Retry-After": "garbage"})
    client.wait()
    assert clock == [60, 60]


@pytest.mark.parametrize(
    "header,delay", [("2", 4), (formatdate(1800000008, usegmt=True), 8), ("NaN", 4)]
)
def test_honor_longer_cooldown_and_bound_rejections(clock, header, delay):
    client = ClickUpClient("test")
    client.on_attempt = Mock()
    client.session.get = Mock(
        return_value=response(
            429, **{"Retry-After": header, "X-RateLimit-Reset": "1800000004"}
        )
    )
    with pytest.raises(APIError, match="HTTP 429"):
        client.get_user()
    assert clock == [delay]
    assert client.on_attempt.call_count == client.session.get.call_count == 2


def test_excessive_cooldown_rejects_locally(clock):
    client = ClickUpClient("test")
    client.session.get = Mock(return_value=response(429, **{"Retry-After": "120"}))
    with pytest.raises(APIError, match="Retry in 120 seconds"):
        client.get_user()
    assert not clock and client.session.get.call_count == 1


def test_safe_read_retries(clock):
    client = ClickUpClient("test")
    client.session.get = Mock(
        side_effect=[requests.Timeout(), response(503), response(200)]
    )
    client.on_attempt = Mock()
    assert client.get_user() == {}
    assert clock == [0.5, 1]
    assert client.on_attempt.call_count == 3


@pytest.mark.parametrize(
    "failure", [requests.Timeout(), requests.ConnectionError(), response(503)]
)
def test_never_repost_ambiguous_comment(clock, failure):
    client = ClickUpClient("test")
    client.session.post = Mock(side_effect=[failure, response(200)])
    with pytest.raises(APIError):
        client.add_task_comment("t", "note")
    assert client.session.post.call_count == 1 and not clock


def test_upload_rewinds_on_rejection(clock, tmp_path, monkeypatch):
    data = tmp_path / "file"
    data.write_bytes(b"payload")
    uploads = []

    def send(url, **kwargs):
        uploads.append(kwargs["files"]["attachment"][1].read())
        return (
            response(429, **{"Retry-After": "2"})
            if len(uploads) == 1
            else response(200)
        )

    monkeypatch.setattr("requests.post", send)
    client = ClickUpClient("test")
    client.on_attempt = Mock()
    client.upload_task_attachment("task", str(data))
    assert uploads == [b"payload"] * 2
    assert clock == [2] and client.on_attempt.call_count == 2


def test_rejection_after_transient_failure_still_respects_reset(clock):
    client = ClickUpClient("test")
    client.session.get = Mock(
        side_effect=[
            response(503),
            response(429, **{"Retry-After": "3"}),
            response(200),
        ]
    )
    assert client.get_user() == {}
    assert clock == [0.5, 3]
