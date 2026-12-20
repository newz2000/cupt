"""JSON views of ClickUp tasks, kept separate from stored API payloads."""

from typing import Any, Dict, List, Optional

from cupt.services.field_service import display_value
from cupt.utils import format_comment_author, format_comment_text


def full_task(task: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Add resolved option names while preserving raw fields and their values."""
    if not task or not task.get("custom_fields"):
        return task
    return {
        **task,
        "custom_fields": [
            {**field, "value_name": display_value(field)}
            if field.get("type") in ("drop_down", "labels", "multi_select")
            else field
            for field in task["custom_fields"]
        ],
    }


def _reference(task):
    return {
        "id": task.get("id"),
        "name": task.get("name"),
        "status": (task.get("status") or {}).get("status"),
    }


def brief_task(
    task: Dict[str, Any],
    parent: Optional[Dict[str, Any]],
    comments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Return a compact task with comments only when requested."""
    owner = task.get("list") or {}
    result = {
        **_reference(task),
        "list": {"id": owner.get("id"), "name": owner.get("name")},
        "parent": {"id": task["parent"], "name": (parent or {}).get("name")}
        if task.get("parent")
        else None,
        "assignees": [
            {"id": u.get("id"), "name": u.get("username")}
            for u in task.get("assignees") or []
        ],
        "tags": [t["name"] for t in task.get("tags") or []],
        "priority": (task.get("priority") or {}).get("priority"),
        "due": task.get("due_date"),
        "url": task.get("url"),
        "description": task.get("markdown_description")
        or task.get("description")
        or "",
        "custom_fields": {
            f["name"]: value
            for f in task.get("custom_fields") or []
            if (value := display_value(f)) not in (None, "", [])
        },
        "dependencies": [
            {"task_id": d.get("task_id"), "depends_on": d.get("depends_on")}
            for d in task.get("dependencies") or []
        ],
    }
    if comments is not None:
        result["comments"] = [
            {
                "author": format_comment_author(c),
                "date": c.get("date"),
                "text": format_comment_text(c),
            }
            for c in comments
        ]
    return result


def context_output(ctx: Dict[str, Any], brief: bool, notes: bool) -> Dict[str, Any]:
    """Project a context response without changing the full JSON envelope."""
    task = ctx["task"]
    parent = ctx["parent_task"]
    if not brief:
        return {
            **ctx,
            "task": full_task(task),
            "parent_task": full_task(parent),
            "siblings": [full_task(s) for s in ctx["siblings"]],
        }
    return {
        "task": brief_task(task, parent, ctx["notes"] if notes else None),
        "parent": _reference(parent) if parent else None,
        "siblings": [_reference(s) for s in ctx["siblings"] if s["id"] != task["id"]]
        if ctx["is_subtask"]
        else [],
        "subtasks": [_reference(t) for t in ctx["subtasks"]],
    }
