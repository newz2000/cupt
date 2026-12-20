import json
from unittest.mock import patch

import pytest

from cupt import APIError, ClickUpClient
from cupt.main import cli
from cupt.state import StateManager


@pytest.fixture
def invoke(runner, mock_config, mock_client):
    mock_client.get_task.return_value = {
        "id": "t1",
        "status": {"status": "Review"},
        "list": {"id": "l1"},
    }
    mock_client.get_list_statuses.return_value = [
        {"status": "Review"},
        {"status": "Working"},
    ]
    mock_client.get_user.return_value = {"user": {"id": 9}}
    mock_client.get_workspaces.return_value = [
        {
            "id": "workspace1",
            "members": [
                {"user": {"username": "Sam", "email": f"s{i}@example.org", "id": i}}
                for i in (1, 2)
            ],
        }
    ]

    def run(*args, text=None):
        ctx = (mock_config, mock_client, "workspace1")
        with patch("cupt.edits.get_client_context", return_value=ctx), patch(
            "cupt.add.get_client_context", return_value=ctx
        ):
            return runner.invoke(cli, list(args), input=text)

    return run


def test_move_and_note(invoke, mock_client):
    result = invoke("move", "t1", "revIEW", "--note", "Ready", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "task_id": "t1",
        "status": "Review",
        "note_added": True,
        "dry_run": False,
    }
    mock_client.update_task.assert_called_once_with("t1", {"status": "Review"})
    mock_client.add_task_comment.assert_called_once_with("t1", "Ready")


def test_move_preview_active(invoke, mock_client):
    StateManager().set_active("t1", "Active")
    result = invoke("--interactive", "move", "Working", "--dry-run", "--note", "Ready")
    assert result.exit_code == 0 and "Would move t1" in result.stderr
    mock_client.update_task.assert_not_called()
    mock_client.add_task_comment.assert_not_called()


def test_invalid_move(invoke, mock_client):
    result = invoke("move", "t1", "bad")
    assert result.exit_code == 4 and "Review, Working" in result.stderr
    mock_client.update_task.assert_not_called()


def test_move_mismatch(invoke, mock_client):
    assert invoke("move", "t1", "Working", "--note", "Ready").exit_code == 5
    mock_client.add_task_comment.assert_not_called()


def test_note_failed_after_move(invoke, mock_client):
    mock_client.add_task_comment.side_effect = APIError("network error")
    result = invoke("move", "t1", "Review", "--note", "Ready")
    assert result.exit_code == 5 and "Moved t1" in result.stderr


@pytest.mark.parametrize(
    "args,payload,stored",
    [
        (["--name", "Hello"], {"name": "Hello"}, {"name": "Hello"}),
        (
            ["--description", "# Heading"],
            {"markdown_content": "# Heading"},
            {"markdown_description": "# Heading\n"},
        ),
        (["--no-due"], {"due_date": None}, {"due_date": None}),
        (
            ["--due", "1750000000000"],
            {"due_date": 1750000000000, "due_date_time": True},
            {"due_date": "1750000000000", "due_date_time": True},
        ),
        (["--priority", "high"], {"priority": 2}, {"priority": {"id": "2"}}),
        (["--priority", "none"], {"priority": None}, {"priority": None}),
        (["--assign", "me"], {"assignees": {"add": [9]}}, {"assignees": [{"id": "9"}]}),
        (["--unassign", "3"], {"assignees": {"rem": [3]}}, {"assignees": []}),
        (
            [
                "--assign",
                "me",
                "--assign",
                "S1@example.org",
                "--unassign",
                "3",
                "--unassign",
                "4",
                "--priority",
                "Low",
                "--no-due",
                "--name",
                "Test",
            ],
            {
                "assignees": {"add": [9, 1], "rem": [3, 4]},
                "priority": 4,
                "due_date": None,
                "name": "Test",
            },
            {
                "assignees": [{"id": 1}, {"id": 9}],
                "priority": {"id": 4},
                "due_date": None,
                "name": "Test",
            },
        ),
    ],
)
def test_edit(invoke, mock_client, args, payload, stored):
    mock_client.get_task.return_value = mock_client.get_task_markdown.return_value = (
        stored
    )
    result = invoke("edit", "t1", *args, "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == stored
    mock_client.update_task.assert_called_once_with("t1", payload)


@pytest.mark.parametrize(
    "args,expected",
    [
        ([], "nothing to change"),
        (["--assign", "Sam"], "s2@example.org"),
        (["--assign", "ghost"], "Unknown"),
        (["--assign", "me", "--unassign", "9"], "same user"),
        (["--due", "today", "--no-due"], "--no-due"),
        (["--description", "hey", "--description-file", "-"], "Choose"),
    ],
)
def test_reject_invalid(invoke, mock_client, args, expected):
    result = invoke("edit", "t1", *args)
    assert result.exit_code == 4 and expected in result.stderr
    mock_client.update_task.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        ["--name", "Other"],
        ["--priority", "urgent"],
        ["--assign", "9"],
        ["--due", "tomorrow"],
        ["-d", "# Hi"],
    ],
)
def test_edit_mismatch(invoke, mock_client, args):
    mock_client.get_task_markdown.return_value = {"markdown_description": "Hi"}
    result = invoke("edit", "t1", *args)
    assert result.exit_code == 5 and "verification failed" in result.stderr


def test_markdown_input(invoke, mock_client, tmp_path):
    markdown = "## Title\n\n- One\n- Two"
    path = tmp_path / "new.md"
    path.write_text(markdown)
    mock_client.get_task_markdown.return_value = {"markdown_description": markdown}
    for source in (str(path), "-"):
        assert (
            invoke("edit", "t1", "--description-file", source, text=markdown).exit_code
            == 0
        )
        mock_client.update_task.assert_called_with("t1", {"markdown_content": markdown})
        assert (
            invoke(
                "add",
                "New",
                "--list",
                "l1",
                "--description-file",
                source,
                text=markdown,
            ).exit_code
            == 0
        )
        mock_client.create_task.assert_called_with(
            "l1", {"name": "New", "markdown_content": markdown}
        )


def test_markdown_request():
    client = ClickUpClient("test")
    with patch.object(client, "_make_request") as request:
        client.get_task_markdown("t1")
        request.assert_called_once_with(
            "GET", "/task/t1", params={"include_markdown_description": "true"}
        )


def test_clickup_markdown_bullet_normalization(invoke, mock_client):
    source = "## Checks\n\n- First\n- Second"
    mock_client.get_task_markdown.return_value = {
        "markdown_description": "## Checks\n\n*   First\n*   Second\n"
    }
    assert invoke("edit", "t1", "-d", source).exit_code == 0
    assert (
        invoke("edit", "t1", "-d", source.replace("Second", "Changed")).exit_code == 5
    )
    assert invoke("edit", "t1", "-d", source.replace("- ", "")).exit_code == 5
