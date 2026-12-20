"""Profile, credential and schema boundaries for CLI metadata."""

from unittest.mock import Mock

import pytest

from cupt.api import ClickUpClient
from cupt.config import ConfigManager, cupt_home
from cupt.main import cli
from cupt.services.metadata import MetadataCache, identity, lookup, statuses, workspace
from cupt.services.type_service import TypeService
from cupt.usage import _summary


@pytest.mark.parametrize(
    "kind,ttl",
    [
        ("identity", 86400),
        ("members", 3600),
        ("list", 3600),
        ("space", 3600),
        ("teams", 3600),
        ("types", 21600),
    ],
)
def test_ttl_token_and_home_boundaries(tmp_path, kind, ttl, monkeypatch):
    cache = MetadataCache(tmp_path, "a")
    now = 1000
    monkeypatch.setattr("cupt.services.metadata.time", lambda: now)
    cache.write(kind, "1", {"v": 1})
    assert cache.path.stat().st_mode & 0o777 == 0o600
    assert MetadataCache(tmp_path / "other", "a").read(kind, "1") is None
    assert MetadataCache(tmp_path, "b").read(kind, "1") is None
    assert cache.read(kind, "2") is None
    now += ttl - 1
    assert cache.read(kind, "1") == {"v": 1}
    now += 1
    assert cache.read(kind, "1") is None


def test_identity_live_checks_and_rotation(runner, mock_http):
    for args, expected in [
        (["note", "t1", "ok"], 2),
        (["status", "--json"], 2),
        (["status", "--json"], 1),
        (["note", "t1", "ok"], 1),
    ]:
        mock_http.calls.clear()
        result = runner.invoke(cli, args)
        assert result.exit_code == 0, result.output
        assert len(mock_http.calls) == expected
        if args[0] == "status":
            assert mock_http.calls[0][1].endswith("/user")
    config = ConfigManager()
    config.set("auth.access_token", "pk_rotated")
    for _ in range(2):
        mock_http.calls.clear()
        assert runner.invoke(cli, ["note", "t1", "ok"]).exit_code == 0
        assert len(mock_http.calls) == 2
        assert mock_http.calls[0][2] == "pk_rotated"
        config.clear_cache()
    assert _summary(cupt_home())["today"] == 10


def test_refresh_missing_member_types_and_status(tmp_path):
    client = Mock(metadata_cache=MetadataCache(tmp_path, "test"))
    client.get_workspaces.side_effect = [
        [{"id": 1, "name": "A", "members": None}],
        [{"id": 1, "name": "A", "members": [{"user": {"id": 3, "username": "New"}}]}],
    ]
    assert workspace(client, "1")["members"] == []
    for _ in range(2):
        assert workspace(client, "1", ("new",))["members"][0]["id"] == 3
    assert client.get_workspaces.call_count == 2
    client.get_custom_item_types.side_effect = [[], [{"id": 3, "name": "Bug"}]]
    service = TypeService(client)
    assert len(service.list_types("ws")) == 1
    for instance in (service, TypeService(client)):
        assert instance.resolve_names("ws", ["Bug"]) == [3]
    assert client.get_custom_item_types.call_count == 2
    client.get_list_statuses.side_effect = [[{"status": "Open"}], [{"status": "Ready"}]]
    assert statuses(client, "list", "1")[0]["status"] == "Open"
    for _ in range(2):
        assert statuses(client, "list", "1", "ready") == [{"status": "Ready"}]
    assert client.get_list_statuses.call_count == 2
    client.get_space_statuses.return_value = [{"status": "Draft"}]
    assert statuses(client, "space", "1") == [{"status": "Draft"}]


def test_cli_teams_and_offline_types(runner, mock_http):
    for args, cost in [
        (["teams", "--json"], 1),
        (["teams", "--json"], 0),
        (["list", "--type", "Task"], 2),
        (["list", "--offline", "--type", "Task"], 0),
    ]:
        mock_http.calls.clear()
        result = runner.invoke(cli, args)
        assert result.exit_code == 0, result.output
        assert len(mock_http.calls) == cost


def test_damaged_cache_and_no_library_persistence(tmp_path):
    client = ClickUpClient("key")
    client.get_user = Mock(return_value={"user": {"id": 1, "username": "x"}})
    assert identity(client)["id"] == 1
    assert identity(client)["id"] == 1
    assert client.get_user.call_count == 2
    client.metadata_cache = MetadataCache(tmp_path, "test")
    client.metadata_cache.path.write_bytes(b"broken")
    assert lookup(client, "teams", "ws", lambda: [1]) == [1]
