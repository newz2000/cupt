import json
from unittest.mock import patch

import pytest

from cupt.main import cli
from cupt.state import StateManager


@pytest.fixture
def query(mock_client, mock_config, runner):
    def run(*args):
        with patch(
            "cupt.tasks.get_client_context",
            return_value=(mock_config, mock_client, "ws"),
        ):
            result = runner.invoke(cli, ["list", "--all", "--json", *args])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout), result.stderr

    return run


def _pages(count):
    return [
        [
            {"id": f"t{i}", "name": str(i), "status": {"type": "open"}}
            for i in range(p * 100, (p + 1) * 100)
        ]
        for p in range(count)
    ] + [[]]


@pytest.mark.parametrize(
    ("args", "size"),
    [([], 100), (["-n", "250"], 250), (["-n", "1000"], 400), (["-n", "400"], 400)],
)
def test_limit_and_warning(query, mock_client, args, size):
    mock_client.get_workspace_tasks.side_effect = _pages(4)
    tasks, warning = query(*args)
    assert len(tasks) == size
    assert ("showing" in warning) == (size < 400)
    if not args:
        assert "-n" in warning


def test_include_closed_sent_to_server(query, mock_client):
    def page(ws, params):
        closed = params.get("include_closed") == "true"
        return _pages(4 if closed else 2)[params["page"]]

    mock_client.get_workspace_tasks.side_effect = page
    open_tasks, _ = query("-n", "1000")
    all_tasks, _ = query("-n", "1000", "--include-closed")
    assert len(all_tasks) == 400 and len(all_tasks) >= len(open_tasks)


def test_late_matches_and_global_sort(query, mock_client):
    pages = _pages(12)
    for i, page in enumerate(pages[:-1]):
        for t in page:
            t.update(
                tags=[{"name": "a"}], custom_fields=[{"name": "Size", "value": 12 - i}]
            )
        if i >= 10:
            page[0]["tags"].append({"name": "b"})
    mock_client.get_workspace_tasks.side_effect = pages
    tasks, _ = query("--tag", "a", "--tag", "b", "-n", "2")
    assert [t["id"] for t in tasks] == ["t1000", "t1100"]
    mock_client.get_workspace_tasks.side_effect = pages
    tasks, _ = query("--sort", "Size", "-n", "1")
    assert tasks[0]["id"] == "t1100"


@pytest.mark.parametrize("args", [["-n", "1"], ["--tag", "a"]])
def test_partial_list_preserves_short_ids(runner, mock_config, mock_client, args):
    StateManager().reconcile([{"id": "old", "name": "Old"}])
    mock_client.get_workspace_tasks.return_value = [
        {"id": "new", "name": "New", "tags": [{"name": "a"}]},
        {"id": "other", "name": "Other"},
    ]
    with patch(
        "cupt.tasks.get_client_context", return_value=(mock_config, mock_client, "ws")
    ):
        result = runner.invoke(cli, ["--interactive", "list", *args])
    assert result.exit_code == 0
    assert StateManager().short_id_for("old") == "1"


def test_offline_warns_about_truncated_snapshot(runner, mock_config, mock_client):
    mock_client.get_workspace_tasks.side_effect = _pages(2)
    with patch(
        "cupt.tasks.get_client_context", return_value=(mock_config, mock_client, "ws")
    ):
        result = runner.invoke(cli, ["list", "-n", "150"])
        snapshot = mock_config.save_task_cache.call_args.args[0]
        mock_client.get_task.assert_not_called()
        mock_client.get_task_comments.assert_not_called()
        mock_config.load_task_cache.return_value = snapshot
        result = runner.invoke(cli, ["list", "--offline", "--json", "-n", "500"])
    assert len(json.loads(result.stdout)) == 150
    assert "truncated" in result.stderr


def test_repeated_page_fails_instead_of_returning_duplicates(
    mock_client, runner, mock_config
):
    page = _pages(1)[0]
    mock_client.get_workspace_tasks.side_effect = [page, page, []]
    with patch(
        "cupt.tasks.get_client_context", return_value=(mock_config, mock_client, "ws")
    ):
        result = runner.invoke(cli, ["list", "--json", "-n", "250"])
    assert result.exit_code == 5 and not result.stdout
    assert "repeated" in result.stderr
