"""
Shared fixtures for the CUPT test suite.

CLI tests patch the module-level ``get_client_context`` import rather than
the underlying ``ConfigManager`` / ``ClickUpClient`` classes directly, which
keeps each test independent of internal construction details.

Pattern for authenticated CLI tests:
    with patch('cupt.<module>.get_client_context', return_value=(mock_config, mock_client, 'team1')):
        ...

Pattern for auth-error tests (testing the guard itself):
    with patch('cupt.context.ConfigManager') as mock_cm:
        mock_cm.return_value.is_authenticated.return_value = False
        ...

An autouse fixture points CUPT_HOME at a temp directory for every test, so no
test can read or write the real ~/.cupt.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

_FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_cupt_home(tmp_path, monkeypatch):
    """Keep every test out of the developer's real ~/.cupt.

    `StateManager()` and `ConfigManager()` take no arguments in the CLI paths,
    so any test that exercises a command writes the active task, short IDs,
    and caches to the home directory of whoever runs pytest — clobbering their
    real active task. Point CUPT_HOME at a per-test directory instead.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CUPT_PROFILE", raising=False)
    monkeypatch.delenv("CUPT_QUIET", raising=False)
    monkeypatch.setenv("CUPT_HOME", str(tmp_path / "cupt-home"))


@pytest.fixture
def runner():
    return CliRunner()


@pytest.fixture
def mock_config():
    config = MagicMock()
    config.is_authenticated.return_value = True
    config.get.side_effect = lambda key, default=None: {
        "user.workspace_id": "workspace1",
        "user.user_id": "user1",
        "auth.access_token": "token123",
    }.get(key, default)
    config.load_cache.return_value = {}
    config.load_task_detail.return_value = None
    return config


@pytest.fixture
def mock_client():
    return MagicMock()


@pytest.fixture
def fixture_json():
    def _load(relative_path: str):
        path = _FIXTURE_DIR / relative_path
        with open(path, "r") as f:
            return json.load(f)

    return _load


@pytest.fixture
def mock_http(monkeypatch):
    """Run real CLI dispatch and API serialization without making network calls."""
    from requests import Response
    from requests.sessions import Session

    from cupt.config import ConfigManager

    ConfigManager().save_config(
        {
            "auth": {"access_token": "pk_test"},
            "user": {"user_id": 7, "username": "Cached", "workspace_id": "ws"},
        }
    )
    task = {
        "id": "t1",
        "name": "Example",
        "list": {"id": "list1", "name": "Tasks"},
        "status": {"type": "open", "status": "Open"},
        "custom_fields": [{"name": "Size", "id": "size", "type": "number", "value": 2}],
    }
    calls = []

    def respond(session, method, url, **kwargs):
        calls.append((method, url, session.headers.get("Authorization")))
        response = Response()
        response.status_code = 200
        data = {}
        if url.endswith("/user"):
            data = {"user": {"id": 7, "username": "Live", "email": "u@example.com"}}
        elif url.endswith("/team"):
            data = {"teams": [{"id": "ws", "name": "Workspace"}]}
        elif url.endswith("/list/list1"):
            data = {
                "statuses": [
                    {"status": "Open"},
                    {"status": "Review"},
                    {"status": "Closed", "type": "closed"},
                ]
            }
        elif url.endswith("/task/t1"):
            if method.upper() == "PUT":
                for key, value in kwargs["json"].items():
                    task[key] = {"status": value} if key == "status" else value
            data = task
        elif url.endswith("/task"):
            data = task if method.upper() == "POST" else {"tasks": [task]}
        elif url.endswith("/current"):
            data = {"data": getattr(respond, "timer", None)}
        elif url.endswith("/time_entries"):
            data = {"data": []}
        response._content = json.dumps(data).encode()
        return response

    respond.calls = calls
    monkeypatch.setattr(Session, "request", respond)
    return respond
