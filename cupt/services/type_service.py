"""Business logic for ClickUp task types.

ClickUp calls these "custom items" in its REST API and "task types" in its
UI; this module uses the UI's name. A task carries its type as the integer
``custom_item_id``, which is meaningless on its own — callers work with names
("milestone", "Person") and never have to learn the numbers.
"""

import logging
from typing import Any, Dict, List, Optional

from cupt.api import ClickUpClient
from cupt.services.metadata import lookup

logger = logging.getLogger(__name__)

# The default type every workspace has. ClickUp's /custom_item endpoint
# returns only types somebody defined, so the single most common type in any
# workspace is missing from it. Synthesizing it here is what makes `cupt
# types` match the values that actually appear on tasks — without it, the 439
# ordinary tasks in a workspace have a type that cannot be named or filtered.
DEFAULT_TYPE_ID = 0
DEFAULT_TYPE_NAME = "Task"


class TypeService:
    """Resolve task types between their names and their ``custom_item_id``."""

    def __init__(self, client: ClickUpClient):
        self.client = client
        self._cache: Dict[str, List[Dict[str, Any]]] = {}

    def list_types(self, workspace_id: str) -> List[Dict[str, Any]]:
        """Every task type in the workspace, default type first.

        Each entry is ``{"id", "name", "description"}``. The default "Task"
        type (id 0) leads the list because it is the one every workspace has
        and the one most tasks carry.
        """
        return self._types(workspace_id)

    def _types(self, workspace_id, accept=None):
        cached = self._cache.get(workspace_id)
        if cached is not None and (accept is None or accept(cached)):
            return cached
        types = lookup(
            self.client,
            "types",
            workspace_id,
            lambda: self._fetch(workspace_id),
            accept,
        )
        self._cache[workspace_id] = types
        return types

    def _fetch(self, workspace_id):
        types = [
            {
                "id": DEFAULT_TYPE_ID,
                "name": DEFAULT_TYPE_NAME,
                "description": "Default ClickUp task",
            }
        ]
        for item in self.client.get_custom_item_types(workspace_id):
            types.append(
                {
                    "id": item.get("id"),
                    "name": item.get("name"),
                    "description": item.get("description"),
                }
            )
        return types

    def resolve_names(self, workspace_id: str, names: List[str]) -> List[int]:
        """Turn type names into the ids ClickUp's ``custom_items[]`` filter wants.

        Matching is case-insensitive with surrounding whitespace stripped,
        because the built-in types are snake_case (``form_response``) while
        workspace-defined ones are free text (``Corp Matter``).

        Raises:
            ValueError: naming the unknown type and listing the valid ones. An
                unknown name must not quietly filter to nothing — an empty
                result would read as "no tasks match" when it really means
                "you typed a type that does not exist".
        """

        def accept(types):
            keys = {(t["name"] or "").strip().casefold() for t in types}
            return all(name.strip().casefold() in keys for name in names)

        available = self._types(workspace_id, accept)
        by_name = {(t["name"] or "").strip().casefold(): t["id"] for t in available}

        resolved = []
        for name in names:
            key = name.strip().casefold()
            if key not in by_name:
                valid = ", ".join(str(t["name"]) for t in available)
                raise ValueError(f"Unknown task type '{name}'. Valid types: {valid}")
            resolved.append(by_name[key])
        return resolved

    def name_for(self, workspace_id: str, type_id: Optional[int]) -> Optional[str]:
        """The display name for a ``custom_item_id``, or None if unrecognized.

        ClickUp omits ``custom_item_id`` on some payloads; a missing value
        means the default type, not an unknown one.
        """
        if type_id is None:
            type_id = DEFAULT_TYPE_ID
        for entry in self._types(
            workspace_id, lambda types: any(t["id"] == type_id for t in types)
        ):
            if entry["id"] == type_id:
                return entry["name"]
        logger.debug("task type id %r is not defined in this workspace", type_id)
        return None
