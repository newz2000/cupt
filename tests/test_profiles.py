import json
from pathlib import Path
from unittest.mock import patch

import click
import pytest

from cupt import APIError
from cupt.config import ConfigManager, cupt_home
from cupt.main import cli
from cupt.profiles import READ_COMMANDS, WRITE_COMMANDS


def _profile(name, token="pk_agent"):
    path = Path.home() / (".cupt" if name == "default" else f".cupt-profiles/{name}")
    ConfigManager(path / "config.yaml").save_config(
        {
            "auth": {"access_token": token},
            "user": {"workspace_id": "ws", "username": name, "user_id": 7},
        }
    )
    return path


@pytest.fixture
def accounts(mock_http, monkeypatch):
    monkeypatch.delenv("CUPT_HOME")
    monkeypatch.setenv("CUPT_INTERACTIVE", "0")
    return _profile("default", "pk_default"), _profile("bot")


def test_precedence(accounts, runner, monkeypatch, mock_http):
    default, bot = accounts

    def check(args, expected):
        r = runner.invoke(cli, [*args, "status", "--json"])
        assert json.loads(r.stdout)["config_home"] == str(expected)
        assert cupt_home() == default

    check([], default)
    monkeypatch.setenv("CUPT_PROFILE", "bot")
    check([], bot)
    check(["--profile", "default"], default)
    monkeypatch.setenv("CUPT_HOME", str(default))
    check(["--profile", "bot"], default)


def test_unknown_profile(accounts, runner, mock_http):
    r = runner.invoke(cli, ["--profile", "../bad", "list"])
    assert r.exit_code == 2 and "default, bot" in r.stderr
    assert not mock_http.calls


def test_inventory(accounts, runner, mock_http):
    _profile("broken", "")
    bad = _profile("bad")
    (bad / "config.yaml").write_text("token: [SECRET")
    result = runner.invoke(cli, ["profiles", "--json"])
    rows = {r["name"]: r for r in json.loads(result.stdout)}
    assert rows["default"]["default"] and not rows["bot"]["default"]
    assert rows["bot"]["user"] == {
        "id": 7,
        "username": "Live",
        "email": "u@example.com",
    }
    assert rows["bot"]["workspace"]["name"] == "Workspace"
    assert rows["broken"]["error"] and rows["bad"]["error"]
    assert "SECRET" not in result.output
    with patch(
        "cupt.profiles.ClickUpClient.get_user", side_effect=APIError("HTTP 403")
    ):
        result = runner.invoke(cli, ["profiles"])
    assert "bot  HTTP 403" in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        ["note", "t1", "hi"],
        ["tag", "remove", "t1", "x"],
        ["move", "t1", "Review"],
        ["edit", "t1", "--name", "Name"],
        ["attach", "add", "t1", "README.md"],
    ],
)
def test_guard_no_http(accounts, runner, mock_http, args):
    result = runner.invoke(
        cli, ["--no-interactive", *args], prog_name="python -m cupt.main"
    )
    assert result.exit_code == 4 and not result.stdout and not mock_http.calls
    assert (
        "bot (7)" in result.stderr
        and "default (7)" in result.stderr
        and "CUPT_PROFILE" in result.stderr
    )


@pytest.mark.parametrize(
    "args",
    [
        ["list", "--json"],
        ["work", "--json"],
        ["field", "list", "t1"],
        ["move", "t1", "Review", "--dry-run"],
        ["done", "t1", "--dry-run"],
    ],
)
def test_read_allowed(accounts, runner, mock_http, args):
    r = runner.invoke(cli, args)
    assert r.exit_code == 0 and "acted as" not in r.stderr
    assert all(m.upper() == "GET" for m, _, _ in mock_http.calls)


@pytest.mark.parametrize("mode", ["single", "flag", "env", "home", "interactive"])
def test_allowed_writes(accounts, runner, mock_http, monkeypatch, mode):
    args = []
    if mode == "single":
        (accounts[1] / "config.yaml").unlink()
    if mode == "flag":
        args = ["--profile", "bot"]
    if mode == "env":
        monkeypatch.setenv("CUPT_PROFILE", "bot")
    if mode == "home":
        monkeypatch.setenv("CUPT_HOME", str(accounts[1]))
    if mode == "interactive":
        args = ["--interactive"]
    result = runner.invoke(cli, [*args, "note", "t1", "Hi"])
    expected = "default" if mode in ("single", "interactive") else "bot"
    assert result.exit_code == 0 and f"[profile: {expected}]" in result.stderr
    assert mock_http.calls[-1][2] == (
        "pk_default" if expected == "default" else "pk_agent"
    )


@pytest.mark.parametrize("flag", [True, False])
def test_quiet(runner, mock_http, flag):
    r = runner.invoke(
        cli,
        (["--quiet"] if flag else []) + ["note", "t1", "Hello"],
        env={} if flag else {"CUPT_QUIET": "1"},
    )
    assert r.exit_code == 0 and "acted as" not in r.stderr


def test_no_identity_for_noop_or_failure(runner, mock_http):
    result = runner.invoke(cli, ["time", "stop"])
    assert result.exit_code == 0 and "acted as" not in result.stderr
    ConfigManager().clear_cache()
    with patch("cupt.context.ClickUpClient.get_user", side_effect=APIError("HTTP 401")):
        result = runner.invoke(cli, ["note", "t1", "Hello"])
    assert result.exit_code == 5 and "acted as" not in result.stderr
    assert all(m.upper() == "GET" for m, _, _ in mock_http.calls)


def test_every_leaf_classified():
    def leaves(command, prefix=""):
        for name, child in command.commands.items():
            if isinstance(child, click.Group):
                yield from leaves(child, prefix + name + " ")
            else:
                yield prefix + name

    assert set(leaves(cli)) == READ_COMMANDS | WRITE_COMMANDS
    assert not READ_COMMANDS & WRITE_COMMANDS


@pytest.mark.parametrize("guess,correct", [("comments", "notes"), ("get", "show")])
def test_typo_help(runner, guess, correct):
    r = runner.invoke(cli, [guess])
    assert r.exit_code == 2 and f"cupt {correct}" in r.stderr


def test_legacy_profile_and_name_collision(accounts, runner, mock_http):
    default, bot = accounts
    legacy = Path.home() / ".cupt-bot"
    bot.rename(legacy)
    result = runner.invoke(cli, ["note", "t1", "Hi"])
    assert result.exit_code == 4 and not mock_http.calls
    result = runner.invoke(cli, ["--profile", "bot", "status", "--json"])
    assert json.loads(result.stdout)["config_home"] == str(legacy)
    _profile("bot", "pk_other")
    result = runner.invoke(cli, ["--profile", "bot", "note", "t1", "Hi"])
    assert result.exit_code == 2 and "CUPT_HOME" in result.stderr
    assert all(m.upper() == "GET" for m, _, _ in mock_http.calls)
    inventory = json.loads(runner.invoke(cli, ["profiles", "--json"]).stdout)
    assert {r["config_home"] for r in inventory} == {
        str(default),
        str(legacy),
        str(bot),
    }


def test_profile_never_echoes_bad_header(accounts, runner, mock_http):
    _profile("broken", " pk_SECRET")
    with patch(
        "cupt.profiles.ClickUpClient.get_user",
        side_effect=APIError("Invalid header: ' pk_SECRET'"),
    ):
        result = runner.invoke(cli, ["profiles", "--json"])
    assert "pk_SECRET" not in result.output
    assert all(row["error"] for row in json.loads(result.stdout))


def test_usage_for_inventory_is_per_profile(accounts, runner, mock_http):
    result = runner.invoke(cli, ["--stats", "profiles", "--json"])
    assert result.exit_code == 0 and "4 API requests" in result.stderr
    assert len(json.loads(result.stdout)) == 2
    assert runner.invoke(cli, ["--profile", "bot", "list", "--json"]).exit_code == 0
    for name, count in (("default", 2), ("bot", 3)):
        result = runner.invoke(cli, ["--profile", name, "usage", "--json"])
        data = json.loads(result.stdout)
        assert data["profile"] == name and data["today"] == count
        assert data["by_command"]["profiles"] == 2
    assert len(mock_http.calls) == 5
