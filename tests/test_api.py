import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from cupt.api import ClickUpClient
from cupt.exceptions import APIError


@pytest.fixture
def mock_session():
    with patch("requests.Session") as mock:
        yield mock.return_value


@pytest.fixture
def client(mock_session):
    return ClickUpClient("test_token")


def test_get_user(client, mock_session):
    mock_session.get.return_value.json.return_value = {"user": {"username": "testuser"}}
    mock_session.get.return_value.status_code = 200

    user = client.get_user()
    assert user["user"]["username"] == "testuser"
    mock_session.get.assert_called_once()


def test_get_workspaces(client, mock_session):
    mock_session.get.return_value.json.return_value = {
        "teams": [{"id": "123", "name": "Workspace 1"}]
    }
    mock_session.get.return_value.status_code = 200

    workspaces = client.get_workspaces()
    assert len(workspaces) == 1
    assert workspaces[0]["name"] == "Workspace 1"


def test_get_workspace_tasks(client, mock_session):
    mock_session.get.return_value.json.return_value = {
        "tasks": [{"id": "abc", "name": "Task 1"}]
    }
    mock_session.get.return_value.status_code = 200

    tasks = client.get_workspace_tasks("123", {"archived": "false"})
    assert len(tasks) == 1
    assert tasks[0]["id"] == "abc"

    # Verify params were passed
    args, kwargs = mock_session.get.call_args
    assert kwargs["params"]["archived"] == "false"


def test_get_teams(client, mock_session):
    """get_teams() returns user-groups (what the ClickUp UI calls 'teams').

    The underlying REST URL is `/group` for historical reasons; the
    `team_id` query param is the workspace ID despite the legacy name.
    """
    mock_session.get.return_value.json.return_value = {
        "groups": [
            {"id": "g1", "name": "MattTech", "members": [{"id": "u1"}]},
            {"id": "g2", "name": "AI Agent", "members": []},
        ]
    }
    mock_session.get.return_value.status_code = 200

    teams = client.get_teams("workspace1")
    assert len(teams) == 2
    assert teams[0]["name"] == "MattTech"
    # `team_id` is ClickUp's historical param name for the workspace ID.
    assert mock_session.get.call_args[1]["params"] == {"team_id": "workspace1"}


def test_get_tasks_by_ids(client, mock_session):
    mock_session.get.return_value.json.return_value = {"tasks": [{"id": "t1"}]}
    mock_session.get.return_value.status_code = 200

    res = client.get_tasks_by_ids("team1", ["t1", "t2"])
    assert len(res) == 1
    assert "ids[]" in mock_session.get.call_args[1]["params"]


def test_update_task(client, mock_session):
    mock_session.put.return_value.json.return_value = {"id": "t1"}
    mock_session.put.return_value.status_code = 200

    res = client.update_task("t1", {"status": "done"})
    assert res["id"] == "t1"
    mock_session.put.assert_called_once()


def test_timer_methods(client, mock_session):
    # Start
    mock_session.post.return_value.json.return_value = {"id": "entry1"}
    mock_session.post.return_value.status_code = 200
    client.start_timer("team1", "task1")

    # Verify tid is in start payload
    args, kwargs = mock_session.post.call_args
    assert kwargs["json"]["task_id"] == "task1"
    assert kwargs["json"]["tid"] == "task1"

    # Stop
    client.stop_timer("team1")

    # Current
    mock_session.get.return_value.json.return_value = {"data": {"id": "entry1"}}
    res = client.get_running_timer("team1")
    assert res["id"] == "entry1"


def test_add_time_entry(client, mock_session):
    mock_session.post.return_value.json.return_value = {"id": "new_entry"}
    mock_session.post.return_value.status_code = 200
    res = client.add_time_entry("team1", "task1", 3600000, "desc")
    assert res["id"] == "new_entry"

    # Verify tid is in add payload
    args, kwargs = mock_session.post.call_args
    assert kwargs["json"]["task_id"] == "task1"
    assert kwargs["json"]["tid"] == "task1"
    assert kwargs["json"]["duration"] == 3600000


def test_hierarchy_methods(client, mock_session):
    # Spaces
    mock_session.get.return_value.json.return_value = {"spaces": [{"id": "s1"}]}
    assert client.get_spaces("team1")[0]["id"] == "s1"

    # Lists
    mock_session.get.return_value.json.return_value = {"lists": [{"id": "l1"}]}
    assert client.get_lists("space1")[0]["id"] == "l1"


def test_get_task(client, mock_session):
    mock_session.get.return_value.json.return_value = {"id": "t1", "name": "Task 1"}
    mock_session.get.return_value.status_code = 200
    task = client.get_task("t1")
    assert task["id"] == "t1"


def test_get_running_timer_returns_none_on_error(client, mock_session):
    import requests

    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.text = "Not found"
    mock_response.json.return_value = {}
    mock_session.get.return_value.raise_for_status.side_effect = (
        requests.exceptions.HTTPError(response=mock_response)
    )
    result = client.get_running_timer("team1")
    assert result is None


def test_get_task_comments(client, mock_session):
    mock_session.get.return_value.json.return_value = {"comments": [{"id": "c1"}]}
    mock_session.get.return_value.status_code = 200
    comments = client.get_task_comments("t1")
    assert len(comments) == 1
    assert comments[0]["id"] == "c1"


def test_add_task_comment(client, mock_session):
    mock_session.post.return_value.json.return_value = {"id": "c1"}
    mock_session.post.return_value.status_code = 200
    res = client.add_task_comment("t1", "Hello")
    assert res["id"] == "c1"
    _, kwargs = mock_session.post.call_args
    assert kwargs["json"]["comment_text"] == "Hello"


def test_api_json_decode_error(client, mock_session):
    import json

    mock_session.get.return_value.status_code = 200
    mock_session.get.return_value.raise_for_status.return_value = None
    mock_session.get.return_value.json.side_effect = json.JSONDecodeError(
        "error", "", 0
    )
    with pytest.raises(Exception) as excinfo:
        client.get_user()
    assert "Invalid JSON" in str(excinfo.value)


def test_get_task_children(client, mock_session):
    mock_session.get.return_value.json.return_value = {"tasks": [{"id": "s1"}]}
    mock_session.get.return_value.status_code = 200
    children = client.get_task_children("team1", "parent1")
    assert children[0]["id"] == "s1"
    _, kwargs = mock_session.get.call_args
    assert kwargs["params"]["parent"] == "parent1"


def test_get_list_statuses(client, mock_session):
    mock_session.get.return_value.json.return_value = {
        "statuses": [{"status": "Done", "type": "closed"}]
    }
    mock_session.get.return_value.status_code = 200
    statuses = client.get_list_statuses("l1")
    assert statuses[0]["status"] == "Done"


def test_get_space_statuses(client, mock_session):
    mock_session.get.return_value.json.return_value = {
        "statuses": [{"status": "Done", "type": "closed"}]
    }
    mock_session.get.return_value.status_code = 200
    statuses = client.get_space_statuses("s1")
    assert statuses[0]["status"] == "Done"


def test_api_error_handling(client, mock_session):
    import requests

    mock_session.get.return_value.status_code = 401
    mock_session.get.return_value.text = "Unauthorized"
    mock_session.get.return_value.raise_for_status.side_effect = (
        requests.exceptions.HTTPError(response=mock_session.get.return_value)
    )

    with pytest.raises(Exception) as excinfo:
        client.get_user()
    assert "HTTP 401" in str(excinfo.value)


def test_upload_task_attachment_no_json_content_type(client, tmp_path):
    """
    Regression: uploads must NOT carry Content-Type: application/json.
    `requests` only generates the correct multipart boundary header when
    Content-Type is unset; a stray JSON header corrupts the upload.
    """
    upload_file = tmp_path / "x.bin"
    upload_file.write_bytes(b"abc123")

    fake_response = MagicMock()
    fake_response.json.return_value = {"id": "a1", "title": "x.bin"}
    fake_response.raise_for_status.return_value = None

    with patch("cupt.api.requests.post", return_value=fake_response) as mock_post:
        result = client.upload_task_attachment("t1", str(upload_file))
        assert result["id"] == "a1"
        _, kwargs = mock_post.call_args
        # Auth must be present, but Content-Type must NOT be — let requests
        # generate the multipart boundary itself.
        assert kwargs["headers"]["Authorization"] == "test_token"
        assert "Content-Type" not in kwargs["headers"]
        assert "content-type" not in {k.lower() for k in kwargs["headers"]}
        # File must be sent via multipart `files=`, not `data=`/`json=`.
        assert "files" in kwargs
        assert "json" not in kwargs


def test_upload_task_attachment_uses_filename_override(client, tmp_path):
    upload_file = tmp_path / "actual.bin"
    upload_file.write_bytes(b"abc")

    fake_response = MagicMock()
    fake_response.json.return_value = {"id": "a1", "title": "renamed.bin"}
    fake_response.raise_for_status.return_value = None

    with patch("cupt.api.requests.post", return_value=fake_response) as mock_post:
        client.upload_task_attachment("t1", str(upload_file), filename="renamed.bin")
        _, kwargs = mock_post.call_args
        sent_name, _ = kwargs["files"]["attachment"]
        assert sent_name == "renamed.bin"


def test_session_has_no_global_content_type():
    """
    Regression: Content-Type must NOT live on the session. It belongs
    on individual JSON requests inside _make_request — leaving it on the
    session corrupts multipart uploads (see test_upload_task_attachment_no_json_content_type).

    Uses a real ClickUpClient (no session mocking) so we inspect the
    actual session.headers populated by __init__.
    """
    real_client = ClickUpClient("test_token")
    # requests uses a CaseInsensitiveDict — both spellings would match.
    assert "Content-Type" not in real_client.session.headers
    assert "content-type" not in real_client.session.headers
    assert real_client.session.headers["Authorization"] == "test_token"


def test_post_request_carries_json_content_type(client, mock_session):
    """POST/PUT requests still get Content-Type: application/json per-request."""
    mock_session.post.return_value.json.return_value = {"ok": True}
    mock_session.post.return_value.status_code = 200
    client.add_task_comment("t1", "hi")
    _, kwargs = mock_session.post.call_args
    assert kwargs["headers"] == {"Content-Type": "application/json"}


# ---------------------------------------------------------------------------
# Error reporting: ClickUp's own code, and who was refused
# ---------------------------------------------------------------------------


def _http_error_client(status_code, payload, identity=None):
    """A client whose next request fails with `payload` at `status_code`."""
    client = ClickUpClient("token", identity=identity)
    response = MagicMock()
    response.status_code = status_code
    response.text = json.dumps(payload)
    response.json.return_value = payload
    err = requests.exceptions.HTTPError(response=response)
    response.raise_for_status.side_effect = err
    client.session.get = MagicMock(return_value=response)
    return client


def test_api_error_carries_clickups_own_error_code():
    """ClickUp's ECODE (FIELD_220, …) is far more specific than its prose and
    is what a script branches on, so it must survive verbatim."""
    client = _http_error_client(
        400, {"err": "Value must be a number", "ECODE": "FIELD_220"}
    )
    with pytest.raises(APIError) as exc:
        client.get_task("abc")
    assert "FIELD_220" in str(exc.value)
    assert "Value must be a number" in str(exc.value)


def test_api_error_without_ecode_is_unchanged():
    client = _http_error_client(400, {"err": "Bad request"})
    with pytest.raises(APIError) as exc:
        client.get_task("abc")
    assert "HTTP 400: Bad request" in str(exc.value)
    assert "[" not in str(exc.value)


@pytest.mark.parametrize("status_code", [401, 403])
def test_permission_failure_names_the_identity_that_was_refused(status_code):
    """Permission failures are identity-specific and the caller may be running
    as a service account, so the message must say who was refused."""
    client = _http_error_client(
        status_code,
        {"err": "Team not authorized", "ECODE": "OAUTH_027"},
        identity="user 14740268 (matt)",
    )
    with pytest.raises(APIError) as exc:
        client.get_task("abc")
    assert "refused for user 14740268 (matt)" in str(exc.value)


def test_non_permission_failure_does_not_name_an_identity():
    """A 404 is not about who you are; naming an identity there misleads."""
    client = _http_error_client(
        404, {"err": "Task not found"}, identity="user 14740268 (matt)"
    )
    with pytest.raises(APIError) as exc:
        client.get_task("abc")
    assert "refused for" not in str(exc.value)


def test_permission_failure_without_a_known_identity_says_nothing_extra():
    client = _http_error_client(403, {"err": "Team not authorized"})
    with pytest.raises(APIError) as exc:
        client.get_task("abc")
    assert "refused for" not in str(exc.value)


# ---------------------------------------------------------------------------
# DELETE carries query parameters
# ---------------------------------------------------------------------------


def test_delete_passes_query_params():
    """ClickUp takes the dependency pair as query params on a DELETE; dropping
    them silently removed nothing."""
    client = ClickUpClient("token")
    response = MagicMock()
    response.json.return_value = {}
    client.session.delete = MagicMock(return_value=response)

    client.remove_task_dependency("task1", "task2")

    _args, kwargs = client.session.delete.call_args
    assert kwargs["params"] == {"depends_on": "task2"}


def test_remove_task_custom_field_sends_no_params():
    client = ClickUpClient("token")
    response = MagicMock()
    response.json.return_value = {}
    client.session.delete = MagicMock(return_value=response)

    client.remove_task_custom_field("task1", "field1")

    url = client.session.delete.call_args[0][0]
    assert url.endswith("/task/task1/field/field1")
    assert client.session.delete.call_args[1]["params"] is None


def test_set_task_custom_field_posts_the_value_under_a_value_key():
    client = ClickUpClient("token")
    response = MagicMock()
    response.json.return_value = {}
    client.session.post = MagicMock(return_value=response)

    client.set_task_custom_field("task1", "field1", 3)

    url = client.session.post.call_args[0][0]
    assert url.endswith("/task/task1/field/field1")
    assert client.session.post.call_args[1]["json"] == {"value": 3}


def test_invalid_header_does_not_expose_token():
    import pytest

    from cupt import APIError, ClickUpClient

    with pytest.raises(APIError) as info:
        ClickUpClient(" pk_test_private").get_user()
    assert "pk_test_private" not in str(info.value)
    assert "Invalid HTTP header" in str(info.value)


def test_upload_invalid_header_does_not_expose_token(tmp_path):
    import pytest

    from cupt import APIError, ClickUpClient

    example = tmp_path / "file.txt"
    example.write_text("sample")
    with pytest.raises(APIError) as info:
        ClickUpClient(" pk_test_private").upload_task_attachment(
            "example", str(example)
        )
    assert "pk_test_private" not in str(info.value)
