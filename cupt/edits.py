"""Task move and edit commands."""

import json
from typing import Optional, TextIO, Tuple

import click

from cupt.context import get_client_context
from cupt.errors import EXIT_INVALID_INPUT, fail
from cupt.resolver import IDResolutionError, resolve_task_id
from cupt.services.task_write_service import PRIORITIES, TaskWriteService
from cupt.task_output import full_task
from cupt.utils import parse_due_date, print_success


def read_description(text: Optional[str], source: Optional[TextIO]) -> Optional[str]:
    """Read one Markdown source, including standard input."""
    if source is None:
        return text
    if text is not None:
        fail(
            "Choose --description or --description-file, not both.",
            code=EXIT_INVALID_INPUT,
        )
    try:
        return source.read()
    except (OSError, UnicodeError) as exc:
        fail(str(exc), code=EXIT_INVALID_INPUT)


@click.command(name="move")
@click.argument("task_id", required=False)
@click.argument("status", required=False)
@click.option("--note", help="Post a comment after verifying the move")
@click.option(
    "--dry-run", is_flag=True, help="Preview the status change without writing"
)
@click.option("--json", "as_json", is_flag=True, help="Print the move result as JSON")
def move_cmd(
    task_id: Optional[str],
    status: Optional[str],
    note: Optional[str],
    dry_run: bool,
    as_json: bool,
) -> None:
    """Move a task to a named list status, such as review."""
    if status is None:
        status, task_id = task_id, None
    if not status:
        fail("Usage: cupt move [TASK_ID] STATUS", code=EXIT_INVALID_INPUT)
    try:
        task_id = resolve_task_id(task_id)
        _, client, _ = get_client_context(need_workspace=False)
        result = TaskWriteService(client).move(task_id, status, note, dry_run)
    except IDResolutionError as exc:
        fail(str(exc), exc)
    except ValueError as exc:
        fail(str(exc), code=EXIT_INVALID_INPUT)
    except Exception as exc:
        fail(str(exc), exc)
    if as_json:
        click.echo(json.dumps(result))
    else:
        verb = "Would move" if dry_run else "Moved"
        print_success(f"{verb} {task_id} to '{result['status']}'")


@click.command(name="edit")
@click.argument("task_id")
@click.option("--name", help="New task name")
@click.option("--description", "-d", help="Replace the description with Markdown")
@click.option(
    "--description-file",
    type=click.File("r", encoding="utf-8"),
    help="Read Markdown from PATH or - for stdin",
)
@click.option(
    "--assign",
    multiple=True,
    help="Add an assignee by ID, email, name or me (repeatable)",
)
@click.option(
    "--unassign",
    multiple=True,
    help="Remove an assignee by ID, email, name or me (repeatable)",
)
@click.option("--due", help="New due date using the same forms as add --due")
@click.option("--no-due", is_flag=True, help="Remove the due date")
@click.option(
    "--priority",
    type=click.Choice(list(PRIORITIES), case_sensitive=False),
    help="Set priority or clear with none",
)
@click.option("--json", "as_json", is_flag=True, help="Print the updated task as JSON")
def edit_cmd(
    task_id: str,
    name: Optional[str],
    description: Optional[str],
    description_file: Optional[TextIO],
    assign: Tuple[str, ...],
    unassign: Tuple[str, ...],
    due: Optional[str],
    no_due: bool,
    priority: Optional[str],
    as_json: bool,
) -> None:
    """Edit selected task fields and verify the saved values."""
    description = read_description(description, description_file)
    changes = {}
    if name is not None:
        changes["name"] = name
    if description is not None:
        changes["markdown_content"] = description
    if priority is not None:
        changes["priority"] = PRIORITIES[priority]
    try:
        if due is not None:
            if no_due or not due.strip():
                raise ValueError("Supply either a due date or --no-due.")
            changes.update(due_date=parse_due_date(due), due_date_time=True)
        elif no_due:
            changes["due_date"] = None
        if not (changes or assign or unassign):
            raise ValueError("nothing to change")
        task_id = resolve_task_id(task_id)
        _, client, workspace = get_client_context(need_workspace=False)
        task = TaskWriteService(client).edit(
            task_id, changes, workspace, assign, unassign
        )
    except IDResolutionError as exc:
        fail(str(exc), exc)
    except ValueError as exc:
        fail(str(exc), code=EXIT_INVALID_INPUT)
    except Exception as exc:
        fail(str(exc), exc)
    if as_json:
        click.echo(json.dumps(full_task(task)))
    else:
        print_success(f"Updated {task_id}")
