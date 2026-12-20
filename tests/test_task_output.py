import json
from unittest.mock import patch

import pytest

from cupt.main import cli
from cupt.task_output import full_task


@pytest.fixture
def task():
    return {
        "id": "t1",
        "name": "Example",
        "status": {"status": "Open", "color": "red"},
        "list": {"id": "l1", "name": "Tasks"},
        "parent": "p1",
        "custom_fields": [
            {
                "name": "Area",
                "type": "drop_down",
                "value": 0,
                "type_config": {
                    "options": [{"id": "a", "name": "Web", "orderindex": 0}]
                },
            },
            {
                "name": "Topics",
                "type": "labels",
                "value": ["b", "gone"],
                "type_config": {"options": [{"id": "b", "label": "Docs"}]},
            },
            {"name": "Count", "type": "number", "value": 0},
            {"name": "Flag", "type": "checkbox", "value": False},
            {"name": "Empty", "type": "short_text"},
            {"name": "Deleted", "type": "drop_down", "value": 8},
        ],
        "assignees": [{"username": "Agent", "id": 9, "profilePicture": "x" * 2000}],
        "tags": [{"name": "ready"}],
        "priority": {"priority": "normal"},
        "due_date": "1700000000000",
        "description": "Text",
        "markdown_description": "**Text**",
        "dependencies": [{"task_id": "t1", "depends_on": "t2", "type": 1}],
        "url": "https://example.org/t1",
    }


@pytest.fixture
def read(task, runner, mock_config, mock_client):
    mock_client.get_workspace_tasks.return_value = [task]
    mock_client.get_task_markdown.return_value = task
    mock_client.get_task.side_effect = lambda tid: (
        task
        if tid == "t1"
        else {"id": "p1", "name": "Parent", "status": {"status": "Open"}}
    )
    mock_client.get_task_comments.return_value = [
        {"user": {"username": "Writer"}, "date": "123", "comment_text": "Hi"}
    ]
    mock_client.get_task_children.side_effect = lambda ws, parent, params: (
        [task, {"id": "sib", "name": "Sibling"}]
        if parent == "p1"
        else [{"id": "child", "name": "Child"}]
    )

    def invoke(*args):
        ctx = (mock_config, mock_client, "ws")
        with patch("cupt.tasks.get_client_context", return_value=ctx), patch(
            "cupt.fields.get_client_context", return_value=ctx
        ):
            result = runner.invoke(cli, list(args))
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    return invoke


def test_consistent_names(read, task):
    normalized = read("field", "list", "t1", "--json")
    ctx = read("context", "t1", "--json")
    for raw in (
        read("list", "--json")[0],
        read("show", "t1", "--json")["task"],
        ctx["task"],
        ctx["siblings"][0],
    ):
        fields = raw["custom_fields"]
        assert fields[0]["value"] == 0
        assert fields[0]["value_name"] == normalized[0]["value"] == "Web"
        assert fields[1]["value_name"] == normalized[1]["value"] == ["Docs"]
        assert fields[-1]["value_name"] is None
    assert "value_name" not in task["custom_fields"][0]
    assert read("list", "--field", "Area=0", "--json") == []
    assert read("list", "--field", "Area=web", "--json") == [full_task(task)]


def test_brief(read, mock_client):
    result = read("show", "t1", "--brief")
    assert len(json.dumps(result).encode()) < 1500
    assert result == {
        "id": "t1",
        "name": "Example",
        "status": "Open",
        "list": {"id": "l1", "name": "Tasks"},
        "parent": {"id": "p1", "name": "Parent"},
        "assignees": [{"id": 9, "name": "Agent"}],
        "tags": ["ready"],
        "priority": "normal",
        "due": "1700000000000",
        "url": "https://example.org/t1",
        "description": "**Text**",
        "custom_fields": {"Area": "Web", "Topics": ["Docs"], "Count": 0, "Flag": False},
        "dependencies": [{"task_id": "t1", "depends_on": "t2"}],
    }
    mock_client.get_task_comments.assert_not_called()
    assert read("show", "t1", "--brief", "--notes", "--json")["comments"] == [
        {"author": "Writer", "date": "123", "text": "Hi"}
    ]


def test_context_brief(read, mock_client, task):
    result = read("context", "t1", "--brief")
    assert result["parent"] == {"id": "p1", "name": "Parent", "status": "Open"}
    assert result["siblings"] == [{"id": "sib", "name": "Sibling", "status": None}]
    assert result["subtasks"] == [{"id": "child", "name": "Child", "status": None}]
    assert "comments" not in result["task"]
    mock_client.get_task_comments.assert_not_called()
    task["parent"] = None
    top = read("context", "t1", "--brief", "--notes")
    assert top["parent"] is None and not top["siblings"]
    assert top["subtasks"] == result["subtasks"]
    assert top["task"]["comments"][0]["text"] == "Hi"


def test_offline(read, task, mock_config, mock_client):
    mock_config.load_task_detail.return_value = {"task": task, "comments": []}
    assert read("show", "t1", "--offline", "--brief")["description"] == "**Text**"
    assert read("show", "t1", "--offline", "--json")["task"] == full_task(task)
    mock_config.load_task_detail.return_value = None
    mock_config.load_task_cache.return_value = {"tasks": [task]}
    assert read("show", "t1", "--offline", "--brief", "--notes")["comments"] == []
    assert read("show", "t1", "--offline", "--json")["task"] == full_task(task)
    assert read("list", "--offline", "--json") == [full_task(task)]
    assert read("show", "other", "--offline", "--brief") is None
    mock_client.get_task.assert_not_called()
    mock_client.get_task_markdown.assert_not_called()
