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
    path = Path.home() / (".cupt" if name == "default" else f".cupt/profiles/{name}")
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
                if child.invoke_without_command:
                    yield prefix + name
                yield from leaves(child, prefix + name + " ")
            else:
                yield prefix + name

    assert set(leaves(cli)) == READ_COMMANDS | WRITE_COMMANDS
    assert not READ_COMMANDS & WRITE_COMMANDS


@pytest.mark.parametrize("guess,correct", [("comments", "notes"), ("get", "show")])
def test_typo_help(runner, guess, correct):
    r = runner.invoke(cli, [guess])
    assert r.exit_code == 2 and f"cupt {correct}" in r.stderr


def test_only_nested_profiles_discovered(accounts, runner, mock_http, monkeypatch):
    default, bot = accounts
    legacy = Path.home() / ".cupt-bot"
    old = Path.home() / ".cupt-profiles" / "bot"
    for folder in (legacy, old, default / "profiles" / "default"):
        ConfigManager(folder / "config.yaml").set("auth.access_token", "pk_unused")
    result = runner.invoke(cli, ["profiles", "--json"])
    assert [r["config_home"] for r in json.loads(result.stdout)] == [
        str(default),
        str(bot),
    ]
    assert not any(token == "pk_unused" for _, _, token in mock_http.calls)
    monkeypatch.setenv("CUPT_HOME", str(old))
    result = runner.invoke(cli, ["status", "--json"])
    assert json.loads(result.stdout)["config_home"] == str(old)


def test_add_profile_from_token(accounts, runner, mock_http, monkeypatch):
    default, bot = accounts
    old = [(p / "config.yaml").read_bytes() for p in accounts]
    monkeypatch.setenv("CUPT_HOME", str(bot))
    result = runner.invoke(
        cli,
        ["--stats", "--interactive", "profiles", "add", "ai-agent"],
        input="2\npk_private\n",
    )
    assert result.exit_code == 0, result.output
    assert "pk_private" not in result.output and "2 API requests" in result.stderr
    assert [url.rsplit("/", 1)[1] for _, url, _ in mock_http.calls] == ["user", "team"]
    assert old == [(p / "config.yaml").read_bytes() for p in accounts]
    folder = default / "profiles" / "ai-agent"
    assert folder.stat().st_mode & 0o777 == 0o700
    assert (folder / "config.yaml").stat().st_mode & 0o777 == 0o600
    monkeypatch.delenv("CUPT_HOME")
    result = runner.invoke(cli, ["--profile", "ai-agent", "usage", "--json"])
    assert json.loads(result.stdout)["by_command"] == {"profiles add": 2}
    result = runner.invoke(cli, ["--profile", "ai-agent", "status", "--json"])
    data = json.loads(result.stdout)
    assert data["config_home"] == str(folder)
    assert data["workspace"]["id"] == "ws" and data["user"]["id"] == 7
    assert mock_http.calls[-1][2] == "pk_private"
    assert cupt_home() == default


@pytest.mark.parametrize(
    "name",
    [
        "bot",
        "default",
        "DEFAULT",
        ".",
        "..",
        "../outside",
        "a/b",
        "a\\b",
        "bad name",
        "",
    ],
)
def test_add_rejects_bad_names_and_existing_profiles(accounts, runner, mock_http, name):
    result = runner.invoke(cli, ["--interactive", "profiles", "add", name])
    assert result.exit_code == 4, result.output
    assert not mock_http.calls
    assert (
        ConfigManager(accounts[1] / "config.yaml").get("auth.access_token")
        == "pk_agent"
    )


def test_add_symlink_does_not_redirect(accounts, runner, mock_http):
    default, bot = accounts
    (bot.parent / "alias").symlink_to(default, target_is_directory=True)
    assert (
        runner.invoke(cli, ["--interactive", "profiles", "add", "alias"]).exit_code == 4
    )
    assert not mock_http.calls


def test_add_requires_interaction_and_rejects_json(accounts, runner, mock_http):
    result = runner.invoke(cli, ["--no-interactive", "profiles", "add", "new"])
    assert result.exit_code == 4 and "interactive" in result.stderr
    result = runner.invoke(cli, ["profiles", "--json", "add", "new"])
    assert result.exit_code == 2 and result.stdout == ""
    assert not mock_http.calls


def test_failed_auth_can_retry_without_leaving_a_profile(accounts, runner, mock_http):
    folder = accounts[0] / "profiles" / "new"
    args = ["--interactive", "profiles", "add", "new"]
    for value in ("", "2\nbad\n"):
        result = runner.invoke(cli, args, input=value)
        assert result.exit_code != 0 and not folder.exists()
    with patch(
        "cupt.api.ClickUpClient.get_user",
        side_effect=APIError("HTTP 401: token pk_secret"),
    ):
        result = runner.invoke(cli, args, input="2\npk_secret\n")
    assert result.exit_code == 5 and "pk_secret" not in result.output
    assert not folder.exists()
    assert runner.invoke(cli, args, input="2\npk_retry\n").exit_code == 0
    assert (folder / "config.yaml").exists()


def test_add_oauth_without_default(runner, mock_http, monkeypatch):
    monkeypatch.delenv("CUPT_HOME")

    def flow(manager, no_browser):
        assert no_browser
        manager.config.set("auth.access_token", "oauth_token")
        return {"access_token": "oauth_token"}

    with patch("cupt.auth.OAuthManager.start_oauth_flow", flow):
        result = runner.invoke(
            cli,
            ["--interactive", "profiles", "add", "first", "--no-browser"],
            input="1\nclient\nsecret\n",
        )
    assert result.exit_code == 0, result.output
    assert "secret" not in result.output
    assert not (Path.home() / ".cupt" / "config.yaml").exists()
    assert (
        json.loads(runner.invoke(cli, ["profiles", "--json"]).stdout)[0]["name"]
        == "first"
    )
    assert all(token == "oauth_token" for _, _, token in mock_http.calls)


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


def test_add_rejects_incomplete_identity(accounts, runner, mock_http):
    with patch("cupt.api.ClickUpClient.get_user", return_value={"user": {"id": 42}}):
        result = runner.invoke(
            cli, ["--interactive", "profiles", "add", "new"], input="2\npk_secret\n"
        )
    assert result.exit_code == 5 and "pk_secret" not in result.output
    assert not (accounts[0] / "profiles" / "new").exists()
    assert not mock_http.calls


def test_oauth_failure_after_token_exchange_leaves_no_credentials(
    accounts, runner, mock_http
):
    def flow(manager, no_browser):
        manager.config.set("auth.access_token", "oauth_secret")
        manager.config.set("auth.refresh_token", "refresh_secret")
        return {"access_token": "oauth_secret"}

    with patch("cupt.auth.OAuthManager.start_oauth_flow", flow), patch(
        "cupt.api.ClickUpClient.get_workspaces", side_effect=APIError("HTTP 403")
    ):
        result = runner.invoke(
            cli,
            ["--interactive", "profiles", "add", "new"],
            input="1\nclient\nsecret\n",
        )
    assert result.exit_code == 5 and "secret" not in result.output
    assert not (accounts[0] / "profiles" / "new").exists()
    assert not list(accounts[0].glob(".adding-*"))


def test_add_does_not_replace_a_directory_created_during_login(
    accounts, runner, mock_http
):
    destination = accounts[1].parent / "new"
    created = []

    def workspace_response():
        destination.mkdir()
        created.append(destination.stat().st_ino)
        return [{"id": "ws", "name": "Workspace"}]

    with patch("cupt.api.ClickUpClient.get_workspaces", side_effect=workspace_response):
        result = runner.invoke(
            cli, ["--interactive", "profiles", "add", "new"], input="2\npk_example\n"
        )
    assert result.exit_code == 4
    assert destination.stat().st_ino == created[0]
    assert not list(destination.iterdir())


def test_discovery_ignores_symlinked_profiles_and_configs(accounts, runner, mock_http):
    default, bot = accounts
    (bot.parent / "alias").symlink_to(default, target_is_directory=True)
    folder = bot.parent / "linked"
    folder.mkdir()
    (folder / "config.yaml").symlink_to(default / "config.yaml")
    inventory = runner.invoke(cli, ["profiles", "--json"])
    assert [row["name"] for row in json.loads(inventory.stdout)] == ["default", "bot"]
