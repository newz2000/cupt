import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from cupt.api import ClickUpClient
from cupt.exceptions import APIError
from cupt.services.field_service import display_value
from cupt.services.metadata import statuses as schema_statuses

logger = logging.getLogger(__name__)


class TaskService:
    def __init__(self, client: ClickUpClient):
        self.client = client

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------

    def get_filters(
        self, overdue: bool = False, today: bool = False, week: bool = False
    ) -> Dict[str, Any]:
        """Build filter parameters based on options."""
        filters: Dict[str, Any] = {"subtasks": "true", "include_subtasks": "true"}

        if overdue:
            now_ms = int(datetime.now().timestamp() * 1000)
            filters["due_date_lt"] = now_ms
            filters["order_by"] = "due_date"
            filters["reverse"] = True
        elif today:
            today_start = datetime.now().replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            filters["due_date_gt"] = int(today_start.timestamp() * 1000)
            filters["due_date_lt"] = int(
                (today_start + timedelta(days=1)).timestamp() * 1000
            )
            filters["order_by"] = "due_date"
            filters["reverse"] = False
        elif week:
            week_start = datetime.now().replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            filters["due_date_gt"] = int(week_start.timestamp() * 1000)
            filters["due_date_lt"] = int(
                (week_start + timedelta(days=7)).timestamp() * 1000
            )
            filters["order_by"] = "due_date"
            filters["reverse"] = False

        return filters

    # ------------------------------------------------------------------
    # Task listing
    # ------------------------------------------------------------------

    def list_tasks(
        self,
        workspace_id: str,
        user_id: Optional[str] = None,
        overdue: bool = False,
        today: bool = False,
        week: bool = False,
        include_closed: bool = False,
        mine: bool = True,
        max_pages: int = 15,
        tags: Optional[List[str]] = None,
        teams_filter: bool = False,
        statuses: Optional[List[str]] = None,
        deep_scan: bool = False,
        custom_item_ids: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch and filter tasks from the API with pagination.

        Args:
            statuses: Status names to push to ClickUp's server-side
                `statuses[]` filter (OR semantics). Unlike tags or teams,
                ClickUp's team task endpoint supports this natively, so it
                is never applied client-side.
            custom_item_ids: Task type ids (a task's `custom_item_id`) to
                push to ClickUp's server-side `custom_items[]` filter (OR
                semantics). Like `statuses`, this is supported natively by
                the team task endpoint, so it does not need `deep_scan` —
                there is no pagination-starvation hazard the way there is
                for tags/teams/fields. `0` (the default task type) is a
                legitimate value, so this is checked with `is not None`,
                not truthiness.
            teams_filter: The original special case of `deep_scan`, kept
                for backward compatibility with existing callers: when
                True, the caller intends to apply a client-side team
                (user-group) filter to the result. ClickUp has no
                server-side filter for `group_assignees`, so the 100-task
                early-exit would silently truncate matches that live
                further down the result. Setting this flag suppresses the
                early-exit and (for `mine=False`) doubles the page cap from
                5 to 10. Read `last_pages_walked` after the call to report
                search cost to the user.
            deep_scan: The general form of `teams_filter` — set this True
                for any client-side filter (custom fields, list names,
                etc.) that could otherwise be silently starved by the
                pagination cap. Has the identical effect as `teams_filter`;
                either flag (or both) enables deep scanning.
        """
        deep = teams_filter or deep_scan
        return self._collect(
            workspace_id,
            user_id,
            overdue,
            today,
            week,
            include_closed,
            mine,
            tags,
            statuses,
            custom_item_ids,
            page_cap=max_pages if mine else (10 if deep else 5),
            target=None if deep else 100,
        )

    def list_matches(
        self,
        workspace_id: str,
        *,
        limit: int,
        user_id: Optional[str] = None,
        overdue: bool = False,
        today: bool = False,
        week: bool = False,
        include_closed: bool = False,
        mine: bool = True,
        tags: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None,
        custom_item_ids: Optional[List[int]] = None,
        excluded_tags: Optional[List[str]] = None,
        teams: Optional[List[str]] = None,
        list_names: Optional[List[str]] = None,
        fields: Optional[Dict[str, str]] = None,
        hide_subtasks: bool = False,
        sort_field: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Collect matching pages, retaining overflow so callers can report truncation.

        Unlike the bounded v1.1 library query, apply local filters on each page.
        Numeric sorting needs the entire set. Otherwise look for one extra match.
        """

        def narrow(page):
            if hide_subtasks:
                page = [task for task in page if not task.get("parent")]
            page = self.filter_by_tags(page, tags, excluded_tags)
            page = self.filter_by_teams(page, teams)
            page = self.filter_by_list_names(page, list_names)
            return self.filter_by_fields(page, fields)

        tasks = self._collect(
            workspace_id,
            user_id,
            overdue,
            today,
            week,
            include_closed,
            mine,
            tags,
            statuses,
            custom_item_ids,
            page_cap=None,
            target=None if sort_field else limit + 1,
            narrow=narrow,
        )
        return self.sort_by_field(tasks, sort_field) if sort_field else tasks

    def _collect(
        self,
        workspace_id,
        user_id,
        overdue,
        today,
        week,
        include_closed,
        mine,
        tags,
        statuses,
        custom_item_ids,
        *,
        page_cap,
        target,
        narrow=None,
    ):
        filters = self.get_filters(overdue, today, week)

        if mine and user_id:
            filters["assignees[]"] = [user_id]

        # ClickUp's tags[] is OR semantics — server returns tasks bearing ANY
        # of these tags. The caller's --tag AND requirement is then applied
        # client-side over this narrower candidate set.
        if tags:
            filters["tags[]"] = list(tags)

        # statuses[] IS supported server-side by ClickUp's team task
        # endpoint (OR semantics), unlike tags/teams, so no client-side
        # narrowing is needed here.
        if statuses:
            filters["statuses[]"] = list(statuses)

        # custom_items[] IS supported server-side by ClickUp's team task
        # endpoint (OR semantics, confirmed against the live API for id 0
        # too), so — like statuses — no client-side narrowing or deep_scan
        # is needed here. `0` is a real type id, hence `is not None`.
        if custom_item_ids is not None:
            filters["custom_items[]"] = list(custom_item_ids)

        if include_closed:
            filters["include_closed"] = "true"
        if narrow and not (overdue or today or week):
            filters.update(order_by="due_date", reverse=False)

        all_tasks = []
        seen_ids = set()
        pages_walked = 0
        while page_cap is None or pages_walked < page_cap:
            page = self.client.get_workspace_tasks(
                workspace_id, {**filters, "page": pages_walked}
            )
            pages_walked += 1
            short_page = len(page) < 100
            if narrow:
                # Concurrent updates can shift page boundaries. Never count a
                # task twice or walk an endlessly repeated full page.
                unique = [t for t in page if t.get("id") not in seen_ids]
                if not short_page and not unique:
                    raise APIError(
                        "ClickUp repeated a full task page. Retry the query."
                    )
                seen_ids.update(t["id"] for t in unique if "id" in t)
                page = unique
            candidates = (
                page
                if include_closed
                else [
                    t
                    for t in page
                    if t.get("status", {}).get("type") not in ("done", "closed")
                ]
            )
            all_tasks.extend(narrow(candidates) if narrow else candidates)
            if short_page or (target is not None and len(all_tasks) >= target):
                break

        self.last_pages_walked = pages_walked
        all_tasks.sort(
            key=lambda t: (
                t.get("due_date") is None,
                int(t.get("due_date")) if t.get("due_date") else 9_999_999_999_999,
            )
        )
        return all_tasks

    @staticmethod
    def filter_by_tags(
        tasks: List[Dict[str, Any]],
        required: Optional[List[str]] = None,
        excluded: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Filter tasks by tag (case-insensitive).

        - `required`: AND — task must bear every name in this list.
        - `excluded`: OR  — task is dropped if it bears any name in this list.

        Pure function; no I/O.
        """
        if not required and not excluded:
            return tasks
        req = {t.lower() for t in (required or [])}
        exc = {t.lower() for t in (excluded or [])}

        def names(task: Dict[str, Any]) -> set:
            return {(t.get("name") or "").lower() for t in (task.get("tags") or [])}

        def keep(task: Dict[str, Any]) -> bool:
            n = names(task)
            if req and not req.issubset(n):
                return False
            if exc and n & exc:
                return False
            return True

        return [t for t in tasks if keep(t)]

    @staticmethod
    def filter_by_teams(
        tasks: List[Dict[str, Any]],
        required: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Filter tasks by team (user-group) assignee (case-insensitive).

        `required` matches against each team's `id` OR `name`. OR semantics:
        a task is kept if any of its `group_assignees` matches any entry in
        `required`. Pure function; no I/O. ClickUp's filter API doesn't
        expose team assignees as a server-side filter, so this runs over
        whatever the caller already paginated. The task field is named
        `group_assignees` for historical reasons — same concept.
        """
        if not required:
            return tasks
        req = {g.lower() for g in required}

        def keep(task: Dict[str, Any]) -> bool:
            present: set = set()
            for g in task.get("group_assignees") or []:
                gid = g.get("id")
                gname = g.get("name")
                if gid is not None:
                    present.add(str(gid).lower())
                if gname:
                    present.add(gname.lower())
            return bool(req & present)

        return [t for t in tasks if keep(t)]

    @staticmethod
    def field_value(task: Dict[str, Any], name: str) -> Any:
        """
        Return the human-readable value of a custom field, or None if unset.

        Looks up `task["custom_fields"]` for an entry whose name matches
        `name` case-insensitively (surrounding whitespace stripped), then
        hands it to :func:`cupt.services.field_service.display_value`, which
        is the single implementation of "what does this field say" for both
        `cupt field list` and the `--field` / `--sort` filters. Keeping one
        copy is what stops display and filtering from disagreeing: an option
        id never reaches the caller either way, and a value matching no
        current option reads as None in both.

        Pure function; no I/O.
        """
        target = name.strip().lower()
        field = next(
            (
                f
                for f in task.get("custom_fields") or []
                if (f.get("name") or "").strip().lower() == target
            ),
            None,
        )
        if field is None:
            return None
        return display_value(field)

    @staticmethod
    def filter_by_fields(
        tasks: List[Dict[str, Any]],
        required: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Filter tasks by custom field value (case-insensitive, AND semantics).

        Each `required` entry is `field name -> expected value`; the
        expected value is compared case-insensitively as a string against
        `field_value`. A list-valued field (e.g. multi-select) matches if
        any element equals the expected value. A task missing the field
        (`field_value` returns None) is dropped. Pure function; no I/O.
        """
        if not required:
            return tasks

        def keep(task: Dict[str, Any]) -> bool:
            for name, expected in required.items():
                actual = TaskService.field_value(task, name)
                if actual is None:
                    return False
                exp = str(expected).strip().lower()
                if isinstance(actual, list):
                    if not any(str(v).strip().lower() == exp for v in actual):
                        return False
                elif str(actual).strip().lower() != exp:
                    return False
            return True

        return [t for t in tasks if keep(t)]

    @staticmethod
    def filter_by_list_names(
        tasks: List[Dict[str, Any]],
        required: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Filter tasks by list name (case-insensitive, OR semantics).

        Matches `task["list"]["name"]` against any entry in `required`.
        Pure function; no I/O.
        """
        if not required:
            return tasks
        req = {r.lower() for r in required}

        def keep(task: Dict[str, Any]) -> bool:
            list_name = (task.get("list") or {}).get("name")
            return bool(list_name) and list_name.lower() in req

        return [t for t in tasks if keep(t)]

    @staticmethod
    def sort_by_field(tasks: List[Dict[str, Any]], name: str) -> List[Dict[str, Any]]:
        """
        Stable ascending sort by the numeric value of custom field `name`.

        Tasks whose value is missing or non-numeric sort last, keeping
        their relative order (Python's `sorted` is stable). Returns a new
        list; does not mutate `tasks`. Pure function; no I/O.
        """

        def sort_key(task: Dict[str, Any]):
            value = TaskService.field_value(task, name)
            try:
                return (0, float(value))
            except (TypeError, ValueError):
                return (1, 0.0)

        return sorted(tasks, key=sort_key)

    def resolve_parent_names(
        self,
        workspace_id: str,
        tasks: List[Dict[str, Any]],
        parent_cache: Dict[str, str],
    ) -> None:
        """Enrich tasks with parent names using a persistent cache and bulk/individual API fallback."""
        missing_ids = [
            t["parent"]
            for t in tasks
            if t.get("parent") and t["parent"] not in parent_cache
        ]

        if not missing_ids:
            return

        unique_missing = list(set(missing_ids))

        # Bulk fetch first (may not return all parents if they fall outside the
        # current filter view).
        try:
            for i in range(0, len(unique_missing), 100):
                for pt in self.client.get_tasks_by_ids(
                    workspace_id, unique_missing[i : i + 100]
                ):
                    parent_cache[pt["id"]] = pt.get("name", pt["id"])
        except Exception:
            pass

        # Individual fallback for any still-missing parents — fetched concurrently.
        still_missing = [p_id for p_id in unique_missing if p_id not in parent_cache]
        if still_missing:

            def _fetch_one(p_id):
                try:
                    pt = self.client.get_task(p_id)
                    return p_id, pt.get("name", p_id)
                except Exception:
                    return p_id, p_id

            with ThreadPoolExecutor(
                max_workers=min(len(still_missing), 10)
            ) as executor:
                for p_id, name in executor.map(_fetch_one, still_missing):
                    parent_cache[p_id] = name

    # ------------------------------------------------------------------
    # Task completion
    # ------------------------------------------------------------------

    # Status names treated as "closed" when a list has no status explicitly
    # typed `closed`. Lower-cased for case-insensitive matching.
    _DONE_NAMES = frozenset({"complete", "closed", "resolved", "done"})

    def resolve_completion_status(self, task_id: str) -> Dict[str, Any]:
        """
        Figure out which status would mark a task complete, without writing.

        This is the canonical helper for agents that need to mark tasks done
        across lists with diverging status schemas. The resolution rules:

          1. Fetch the task's list statuses (and fall back to the space's
             statuses if the list has none).
          2. Prefer a status explicitly typed `closed`.
          3. Otherwise pick a status whose name matches a common done-name
             (`complete`, `closed`, `resolved`, `done`; case-insensitive).
          4. Last resort: the literal string `"complete"` — which will
             likely 400 from ClickUp, but at least surfaces the problem
             instead of mutating to a wrong status.

        Returns:
            ``{"target": <status name>, "list_id": <id>,
               "list_name": <name or None>, "all_statuses": [<dict>, ...]}``

        Raises:
            ValueError: If the task's list ID cannot be determined.
        """
        return self.resolve_statuses(task_id)

    def resolve_statuses(
        self, task_id: str, requested: Optional[str] = None
    ) -> Dict[str, Any]:
        """Resolve the task's current list and refresh a missing status choice."""
        task = self.client.get_task(task_id)
        list_obj = task.get("list") or {}
        list_id = list_obj.get("id")

        if not list_id:
            raise ValueError(f"Could not find list for task {task_id}")

        statuses = schema_statuses(self.client, "list", list_id, requested)
        if not statuses:
            space_id = (task.get("space") or {}).get("id")
            if space_id:
                statuses = schema_statuses(self.client, "space", space_id, requested)

        target = next(
            (s["status"] for s in statuses if s.get("type") == "closed"), None
        )
        if not target:
            target = next(
                (
                    s["status"]
                    for s in statuses
                    if s.get("status", "").lower() in self._DONE_NAMES
                ),
                "complete",
            )

        return {
            "target": target,
            "list_id": list_id,
            "list_name": list_obj.get("name"),
            "all_statuses": statuses,
        }

    def complete_task(self, task_id: str, note: Optional[str] = None) -> str:
        """
        Mark a task complete and optionally add a note.

        Delegates status resolution to :meth:`resolve_completion_status` so
        the "what status name would be applied" question has exactly one
        implementation. Returns the status name that was applied.

        Raises:
            ValueError: If the task's list ID cannot be determined.
        """
        resolved = self.resolve_completion_status(task_id)
        target_status = resolved["target"]

        self.client.update_task(task_id, {"status": target_status})
        if note:
            self.client.add_task_comment(task_id, note)

        return target_status

    # ------------------------------------------------------------------
    # Task context (for the `cupt context` command)
    # ------------------------------------------------------------------

    def get_task_context(
        self, task_id: str, workspace_id: str, show_completed: bool = False
    ) -> Optional[Dict[str, Any]]:
        """
        Fetch a task with its notes, parent, and siblings/subtasks.

        After the initial get_task() call, notes, parent, and children are
        fetched concurrently via ThreadPoolExecutor(max_workers=3).
        """
        return self._context(
            task_id, workspace_id, show_completed, brief=False, include_notes=True
        )

    def get_brief_context(
        self,
        task_id: str,
        workspace_id: str,
        show_completed: bool = False,
        include_notes: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Request Markdown, optional comments and both levels of related tasks."""
        return self._context(
            task_id,
            workspace_id,
            show_completed,
            brief=True,
            include_notes=include_notes,
        )

    def _context(self, task_id, workspace_id, show_completed, *, brief, include_notes):
        task = (
            self.client.get_task_markdown(task_id)
            if brief
            else self.client.get_task(task_id)
        )
        if not task:
            return None

        p_id = task.get("parent")
        target_parent = p_id if p_id else task_id
        child_params: Dict[str, Any] = {"include_subtasks": "true", "subtasks": "true"}
        if show_completed:
            child_params["include_closed"] = "true"

        # Notes, parent, and children are independent — fetch them concurrently.
        def _fetch_notes():
            return self.client.get_task_comments(task_id) if include_notes else []

        def _fetch_parent():
            if not p_id:
                return None
            try:
                return self.client.get_task(p_id)
            except Exception:
                return None

        def _fetch_children(parent_id):
            children = self.client.get_task_children(
                workspace_id, parent_id, child_params
            )
            if show_completed:
                return children
            return [
                s
                for s in children
                if s.get("status", {}).get("type") not in ("done", "closed")
            ]

        with ThreadPoolExecutor(max_workers=4) as executor:
            fut_notes = executor.submit(_fetch_notes)
            fut_parent = executor.submit(_fetch_parent)
            fut_children = executor.submit(_fetch_children, target_parent)
            subtasks = (
                executor.submit(_fetch_children, task_id)
                if brief and p_id
                else fut_children
            )

        result = {
            "task": task,
            "notes": fut_notes.result(),
            "parent_task": fut_parent.result(),
            "siblings": fut_children.result(),
            "is_subtask": bool(p_id),
        }
        if brief:
            result["subtasks"] = subtasks.result()
        return result
