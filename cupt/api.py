"""
ClickUp API client
"""

import json
import logging
from datetime import datetime
from time import sleep
from typing import Any, Callable, Dict, List, Optional

import requests

from cupt.exceptions import APIError
from cupt.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


class ClickUpClient:
    """ClickUp API client with connection pooling, retry logic, and request timeout."""

    BASE_URL = "https://api.clickup.com/api/v2"
    TIMEOUT = 10  # seconds — prevents the CLI from hanging on a slow/unresponsive API

    def __init__(self, access_token: str, identity: Optional[str] = None):
        self.access_token = access_token
        self.on_write: Optional[Callable[[], None]] = None
        # Label for the authenticated account, used only to say *who* was
        # refused on a 401/403. Permission failures are identity-specific and
        # a caller may be running as a service account, so a bare "403" sends
        # them hunting through the wrong profile. We state the identity that
        # was refused and never guess which one would have succeeded.
        self.identity = identity
        self.session = requests.Session()
        # Only Authorization on the session. Content-Type is set per-request
        # inside _make_request so it never leaks into multipart uploads
        # (which generate their own Content-Type with a boundary).
        self.session.headers.update({"Authorization": self.access_token})

        self.limiter = RateLimiter()
        self.on_attempt: Optional[Callable[[], None]] = None

    def _send(self, method, send):
        # Keep retries above the adapter so every attempt is paced and counted.
        # A rejected 429 can be retried. Never replay an ambiguous POST.
        retried_limit = False
        for attempt in range(4):
            self.limiter.wait()
            if self.on_attempt:
                self.on_attempt()
            try:
                response = send()
            except (requests.ConnectionError, requests.Timeout):
                if method != "GET" or attempt == 3:
                    raise
            else:
                self.limiter.observe(response.status_code, response.headers)
                if response.status_code == 429 and attempt < 3 and not retried_limit:
                    retried_limit = True
                    continue
                if (
                    method == "POST"
                    or response.status_code not in (500, 502, 503, 504)
                    or attempt == 3
                ):
                    return response
            sleep(0.5 * 2**attempt)

    def _make_request(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict] = None,
        params: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """Make an API request with error handling, timeout, and retry."""
        url = f"{self.BASE_URL}/{endpoint.lstrip('/')}"
        logger.debug("%s %s params=%s", method.upper(), url, params)

        # Per-request JSON header only on methods that carry a JSON body.
        json_headers = {"Content-Type": "application/json"}
        try:
            method = method.upper()
            if method in ("GET", "DELETE"):
                kwargs = {"params": params}
            elif method in ("POST", "PUT"):
                kwargs = {"json": data, "headers": json_headers}
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
            send = getattr(self.session, method.lower())
            response = self._send(
                method, lambda: send(url, timeout=self.TIMEOUT, **kwargs)
            )

            response.raise_for_status()
            if method.upper() != "GET" and self.on_write:
                self.on_write()
            return response.json()

        except requests.exceptions.HTTPError as e:
            error_msg = f"HTTP {e.response.status_code}"
            if e.response.text:
                try:
                    error_data = e.response.json()
                    error_msg += f": {error_data.get('err', '')}"
                    # ClickUp's own code (FIELD_220, OAUTH_027, …) is far more
                    # specific than its prose and is what a script should
                    # branch on, so carry it through verbatim.
                    ecode = error_data.get("ECODE")
                    if ecode:
                        error_msg += f" [{ecode}]"
                except json.JSONDecodeError:
                    error_msg += f": {e.response.text[:200]}"
            if e.response.status_code in (401, 403) and self.identity:
                error_msg += f" (refused for {self.identity})"
            logger.debug("API error on %s %s: %s", method, endpoint, error_msg)
            raise APIError(error_msg)
        except requests.exceptions.Timeout:
            msg = f"Request timed out after {self.TIMEOUT}s: {endpoint}"
            logger.debug(msg)
            raise APIError(msg)
        except requests.exceptions.InvalidHeader:
            raise APIError("Invalid HTTP header. Check the configured token.") from None
        except requests.exceptions.RequestException as e:
            msg = f"Request failed: {e}"
            logger.debug(msg)
            raise APIError(msg)
        except json.JSONDecodeError as e:
            msg = f"Invalid JSON response: {e}"
            logger.debug(msg)
            raise APIError(msg)

    # ------------------------------------------------------------------
    # Auth / user
    # ------------------------------------------------------------------

    def get_user(self) -> Dict[str, Any]:
        return self._make_request("GET", "/user")

    def get_workspaces(self) -> List[Dict[str, Any]]:
        """List workspaces the authenticated user belongs to.

        ClickUp's REST URL is still `/team` (historical name); the current
        UI calls these "Workspaces".
        """
        return self._make_request("GET", "/team").get("teams", [])

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------

    def get_workspace_tasks(
        self, workspace_id: str, filters: Optional[Dict] = None
    ) -> List[Dict[str, Any]]:
        params: Dict = {}
        if filters:
            params.update(filters)
        return self._make_request(
            "GET", f"/team/{workspace_id}/task", params=params
        ).get("tasks", [])

    def get_tasks_by_ids(
        self, workspace_id: str, task_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """Bulk-fetch up to 100 tasks by ID."""
        if not task_ids:
            return []
        params = {"ids[]": task_ids[:100], "include_subtasks": "true"}
        return self._make_request(
            "GET", f"/team/{workspace_id}/task", params=params
        ).get("tasks", [])

    def get_task(self, task_id: str) -> Dict[str, Any]:
        return self._make_request("GET", f"/task/{task_id}")

    def get_task_markdown(self, task_id: str) -> Dict[str, Any]:
        """Fetch the task with its Markdown description for editing or compact output."""
        return self._make_request(
            "GET", f"/task/{task_id}", params={"include_markdown_description": "true"}
        )

    def get_task_children(
        self, workspace_id: str, parent_id: str, params: Optional[Dict] = None
    ) -> List[Dict[str, Any]]:
        """Fetch direct subtasks of a task."""
        p: Dict = {"parent": parent_id}
        if params:
            p.update(params)
        return self._make_request("GET", f"/team/{workspace_id}/task", params=p).get(
            "tasks", []
        )

    def update_task(self, task_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        return self._make_request("PUT", f"/task/{task_id}", data=data)

    def create_task(self, list_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """POST /list/{list_id}/task — create a task in the given list."""
        return self._make_request("POST", f"/list/{list_id}/task", data=data)

    def add_task_dependency(self, task_id: str, depends_on: str) -> Dict[str, Any]:
        """Make ``task_id`` blocked by ``depends_on`` (i.e. ``depends_on`` must
        complete before ``task_id`` can)."""
        return self._make_request(
            "POST",
            f"/task/{task_id}/dependency",
            data={"depends_on": depends_on},
        )

    def remove_task_dependency(self, task_id: str, depends_on: str) -> Dict[str, Any]:
        """Remove the link that makes ``task_id`` wait on ``depends_on``.

        ClickUp takes the pair as query parameters on a DELETE, not as a body.
        """
        return self._make_request(
            "DELETE",
            f"/task/{task_id}/dependency",
            params={"depends_on": depends_on},
        )

    # ------------------------------------------------------------------
    # Custom fields
    # ------------------------------------------------------------------

    def set_task_custom_field(
        self, task_id: str, field_id: str, value: Any
    ) -> Dict[str, Any]:
        """Write ``value`` to one custom field on a task.

        The readable name -> field id (and, for a dropdown, option name ->
        option uuid) translation belongs to
        :class:`cupt.services.field_service.FieldService`; this method is the
        HTTP call and nothing else.
        """
        return self._make_request(
            "POST", f"/task/{task_id}/field/{field_id}", data={"value": value}
        )

    def remove_task_custom_field(self, task_id: str, field_id: str) -> Dict[str, Any]:
        """Clear one custom field on a task."""
        return self._make_request("DELETE", f"/task/{task_id}/field/{field_id}")

    # ------------------------------------------------------------------
    # Tags
    # ------------------------------------------------------------------

    def add_task_tag(self, task_id: str, tag_name: str) -> Dict[str, Any]:
        return self._make_request("POST", f"/task/{task_id}/tag/{tag_name}")

    def remove_task_tag(self, task_id: str, tag_name: str) -> Dict[str, Any]:
        return self._make_request("DELETE", f"/task/{task_id}/tag/{tag_name}")

    def upload_task_attachment(
        self, task_id: str, file_path: str, filename: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Upload a file as a task attachment.

        Bypasses the shared session because that session sets
        Content-Type: application/json, which prevents `requests` from
        generating the multipart boundary header and causes the server to
        receive a malformed body (resulting in corrupted attachments).
        """
        import os

        url = f"{self.BASE_URL}/task/{task_id}/attachment"
        name = filename or os.path.basename(file_path)
        headers = {"Authorization": self.access_token}

        try:
            with open(file_path, "rb") as fh:

                def upload():
                    fh.seek(0)
                    return requests.post(
                        url,
                        headers=headers,
                        files={"attachment": (name, fh)},
                        timeout=60,
                    )

                response = self._send("POST", upload)
            response.raise_for_status()
            if self.on_write:
                self.on_write()
            return response.json()
        except requests.exceptions.HTTPError as e:
            msg = f"HTTP {e.response.status_code}: {e.response.text[:200]}"
            raise APIError(msg)
        except requests.exceptions.InvalidHeader:
            raise APIError("Invalid HTTP header. Check the configured token.") from None
        except requests.exceptions.RequestException as e:
            raise APIError(f"Upload failed: {e}")

    # ------------------------------------------------------------------
    # Task types (ClickUp's REST name is "custom items")
    # ------------------------------------------------------------------

    def get_custom_item_types(self, workspace_id: str) -> List[Dict[str, Any]]:
        """List the workspace's task types.

        Note what this does *not* include: the default "Task" type, whose
        `custom_item_id` is 0. ClickUp only returns the types someone defined,
        so the most common type in any workspace is absent here and has to be
        supplied by the caller — see
        :class:`cupt.services.type_service.TypeService`.
        """
        return self._make_request("GET", f"/team/{workspace_id}/custom_item").get(
            "custom_items", []
        )

    # ------------------------------------------------------------------
    # Teams (user-groups within a workspace; ClickUp's REST URL is /group)
    # ------------------------------------------------------------------

    def get_teams(self, workspace_id: str) -> List[Dict[str, Any]]:
        """List teams (user-groups) in a workspace.

        ClickUp's REST URL is still `/group` (historical name); the current
        UI calls these "Teams".
        """
        return self._make_request(
            "GET", "/group", params={"team_id": workspace_id}
        ).get("groups", [])

    # ------------------------------------------------------------------
    # Statuses
    # ------------------------------------------------------------------

    def get_list_statuses(self, list_id: str) -> List[Dict[str, Any]]:
        return self._make_request("GET", f"/list/{list_id}").get("statuses", [])

    def get_space_statuses(self, space_id: str) -> List[Dict[str, Any]]:
        return self._make_request("GET", f"/space/{space_id}").get("statuses", [])

    # ------------------------------------------------------------------
    # Comments / notes
    # ------------------------------------------------------------------

    def get_task_comments(self, task_id: str) -> List[Dict[str, Any]]:
        return self._make_request("GET", f"/task/{task_id}/comment").get("comments", [])

    def add_task_comment(
        self, task_id: str, comment_text: str, notify_all: bool = False
    ) -> Dict[str, Any]:
        data = {
            "comment_text": comment_text,
            "notify_all": notify_all,
            "assignee": None,
        }
        return self._make_request("POST", f"/task/{task_id}/comment", data=data)

    # ------------------------------------------------------------------
    # Time tracking
    # ------------------------------------------------------------------

    def start_timer(
        self, workspace_id: str, task_id: Optional[str] = None
    ) -> Dict[str, Any]:
        data: Dict = {}
        if task_id:
            data["task_id"] = task_id
            data["tid"] = task_id
        return self._make_request(
            "POST", f"/team/{workspace_id}/time_entries/start", data=data
        )

    def stop_timer(self, workspace_id: str) -> Dict[str, Any]:
        return self._make_request("POST", f"/team/{workspace_id}/time_entries/stop")

    def get_running_timer(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        """The workspace's running time entry, or None when nothing is running.

        Swallowing every exception here made a dead token indistinguishable
        from an idle timer: `cupt time status` reported "no timer running" and
        exited 0. Only a 404 means "nothing running" — ClickUp may answer
        either that or a 200 with a null body, and both land on None. Anything
        else (401, 5xx, a timeout) is a real failure and propagates.
        """
        try:
            return self._make_request(
                "GET", f"/team/{workspace_id}/time_entries/current"
            ).get("data")
        except APIError as e:
            if "HTTP 404" in str(e):
                return None
            raise

    def get_time_entries(
        self,
        workspace_id: str,
        start_date: int,
        end_date: int,
        user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch time entries within a date range (timestamps in ms)."""
        params: Dict = {"start_date": start_date, "end_date": end_date}
        if user_id:
            params["assignee"] = user_id
        return self._make_request(
            "GET", f"/team/{workspace_id}/time_entries", params=params
        ).get("data", [])

    def add_time_entry(
        self,
        workspace_id: str,
        task_id: str,
        duration: int,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_ms = int(datetime.now().timestamp() * 1000)
        data: Dict = {
            "task_id": task_id,
            "tid": task_id,
            "duration": duration,
            "start": now_ms - duration,
            "end": now_ms,
        }
        if description:
            data["description"] = description
        return self._make_request(
            "POST", f"/team/{workspace_id}/time_entries", data=data
        )

    # ------------------------------------------------------------------
    # Hierarchy
    # ------------------------------------------------------------------

    def get_spaces(self, workspace_id: str) -> List[Dict[str, Any]]:
        return self._make_request("GET", f"/team/{workspace_id}/space").get(
            "spaces", []
        )

    def get_lists(self, space_id: str) -> List[Dict[str, Any]]:
        return self._make_request("GET", f"/space/{space_id}/list").get("lists", [])
