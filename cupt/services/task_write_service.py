"""Validate targeted ClickUp changes and verify the stored result."""

import re
from typing import Any, Dict, Optional, Sequence

from cupt.api import ClickUpClient
from cupt.exceptions import APIError
from cupt.services.metadata import identity, workspace
from cupt.services.task_service import TaskService

PRIORITIES = {"urgent": 1, "high": 2, "normal": 3, "low": 4, "none": None}


class TaskWriteService:
    def __init__(self, client: ClickUpClient):
        self.client = client

    def move(
        self,
        task_id: str,
        status: str,
        note: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Match a list status exactly, verify the change, then post any note."""
        resolved = TaskService(self.client).resolve_statuses(task_id, status)
        names = [s["status"] for s in resolved["all_statuses"]]
        matches = [s for s in names if s.casefold() == status.strip().casefold()]
        if len(matches) != 1:
            raise ValueError(
                f"Unknown or ambiguous status '{status}'. Valid statuses: {', '.join(names) or '(none)'}"
            )
        target = matches[0]
        if not dry_run:
            self.client.update_task(task_id, {"status": target})
            task = self.client.get_task(task_id)
            actual = (task.get("status") or {}).get("status", "")
            if actual.casefold() != target.casefold():
                raise APIError(
                    f"Status verification failed for {task_id}: expected '{target}', got '{actual}'."
                )
            if note:
                try:
                    self.client.add_task_comment(task_id, note)
                except APIError as exc:
                    raise APIError(
                        f"Moved {task_id} to '{target}', but the note failed: {exc}"
                    ) from exc
        return {
            "task_id": task_id,
            "status": target,
            "dry_run": dry_run,
            "note_added": bool(note and not dry_run),
        }

    def _assignees(self, workspace_id, assign, unassign):
        members = None
        me = None

        def resolve(raw):
            nonlocal members, me
            text = raw.strip().casefold()
            if text.isdecimal():
                return int(text)
            if text == "me":
                if me is None:
                    me = identity(self.client)["id"]
                return int(me)
            if members is None:
                names = tuple(
                    name.strip().casefold()
                    for name in (*assign, *unassign)
                    if not name.strip().isdecimal() and name.strip().casefold() != "me"
                )
                members = workspace(self.client, workspace_id, names)["members"]
            matches = [
                u
                for u in members
                if text
                and text
                in (
                    (u.get("email") or "").casefold(),
                    (u.get("username") or "").casefold(),
                )
            ]
            if not matches:
                raise ValueError(
                    f"Unknown assignee '{raw}'. Use a numeric user ID or workspace email."
                )
            if len(matches) > 1:
                candidates = ", ".join(
                    f"{u.get('username')} ({u['id']}, {u.get('email')})"
                    for u in matches
                )
                raise ValueError(f"Ambiguous assignee '{raw}': {candidates}")
            return int(matches[0]["id"])

        add = list(dict.fromkeys(map(resolve, assign)))
        remove = list(dict.fromkeys(map(resolve, unassign)))
        if set(add).intersection(remove):
            raise ValueError("Cannot assign and unassign the same user.")
        return {key: ids for key, ids in (("add", add), ("rem", remove)) if ids}

    def edit(
        self,
        task_id: str,
        changes: Dict[str, Any],
        workspace_id: Optional[str],
        assign: Sequence[str] = (),
        unassign: Sequence[str] = (),
    ) -> Dict[str, Any]:
        """Update only supplied fields, then verify them in a fresh task read."""
        payload = dict(changes)
        if assign or unassign:
            payload["assignees"] = self._assignees(workspace_id, assign, unassign)
        if not payload:
            raise ValueError("nothing to change")
        self.client.update_task(task_id, payload)
        task = (
            self.client.get_task_markdown(task_id)
            if "markdown_content" in payload
            else self.client.get_task(task_id)
        )
        failed = _mismatches(task, payload)
        if failed:
            raise APIError(
                f"Update sent for {task_id}, but verification failed for {', '.join(failed)}. Check the task before retrying."
            )
        return task


def _normalized_markdown(text: str) -> str:
    # ClickUp re-exports "- item" as "*   item". Compare the list content
    # without interpreting punctuation inside fenced code as formatting.
    lines = []
    fence = None
    for line in text.rstrip().splitlines():
        marker = line.lstrip()[:3]
        if marker in ("```", "~~~"):
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
        elif fence is None:
            line = re.sub(r"^( {0,3})[-*+] +(?=\S)", r"\1- ", line)
        lines.append(line)
    return "\n".join(lines)


def _mismatches(task, payload):
    failed = []
    for key, value in payload.items():
        if key == "assignees":
            ids = {int(a["id"]) for a in task.get(key) or []}
            ok = set(value.get("add", [])) <= ids and not ids.intersection(
                value.get("rem", [])
            )
        elif key == "markdown_content":
            actual = task.get("markdown_description")
            ok = actual is not None and _normalized_markdown(
                actual
            ) == _normalized_markdown(value)
        elif key == "priority":
            ok = str((task.get(key) or {}).get("id")) == str(value)
        elif key == "due_date":
            ok = str(task.get(key)) == str(value)
        else:
            ok = task.get(key) == value
        if not ok:
            failed.append(key)
    return failed
