"""Short-lived CLI metadata, isolated by home, credential and resource ID."""

import json
import logging
import sqlite3
from pathlib import Path
from time import time
from typing import Any, Callable, Optional

from cupt.api import ClickUpClient
from cupt.storage import transaction

log = logging.getLogger(__name__)
_TTL = {
    "identity": 86400,
    "members": 3600,
    "teams": 3600,
    "list": 3600,
    "space": 3600,
    "types": 21600,
}


class MetadataCache:
    def __init__(self, home: Path, credential: str):
        self.path = home / "metadata.sqlite3"
        self.credential = credential

    def read(self, kind: str, scope: str) -> Any:
        """Return only a fresh value from the current credential."""
        if not self.path.exists():
            return None
        try:
            with transaction(self.path) as db:
                row = db.execute(
                    "SELECT data FROM metadata WHERE kind=? AND scope=? AND credential=? AND expires>?",
                    (kind, scope, self.credential, time()),
                ).fetchone()
                return json.loads(row[0]) if row else None
        except (sqlite3.Error, OSError, ValueError):
            log.debug("Metadata unavailable")
            return None

    def write(self, kind: str, scope: str, value: Any) -> None:
        """Store the latest successful lookup, discarding expired or superseded data."""
        try:
            with transaction(self.path) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS metadata (kind TEXT,scope TEXT,credential TEXT,expires REAL,data TEXT,PRIMARY KEY(kind,scope))"
                )
                now = time()
                db.execute(
                    "DELETE FROM metadata WHERE credential!=? OR expires<=?",
                    (self.credential, now),
                )
                db.execute(
                    "INSERT OR REPLACE INTO metadata VALUES(?,?,?,?,?)",
                    (kind, scope, self.credential, now + _TTL[kind], json.dumps(value)),
                )
        except (sqlite3.Error, OSError):
            log.debug("Cannot persist metadata")


def lookup(
    client: ClickUpClient,
    kind: str,
    scope: str,
    fetch: Callable[[], Any],
    accept: Optional[Callable[[Any], bool]] = None,
    *,
    refresh: bool = False,
) -> Any:
    """Refresh a missing or unusable cached lookup exactly once. Library calls stay live."""
    cache = getattr(client, "metadata_cache", None)
    if not isinstance(cache, MetadataCache):
        return fetch()
    if not refresh:
        value = cache.read(kind, scope)
        if value is not None and (accept is None or accept(value)):
            return value
    value = fetch()
    cache.write(kind, scope, value)
    return value


def identity(client: ClickUpClient, *, refresh: bool = False) -> dict:
    """Cache only the user fields needed for attribution and profile displays."""

    def fetch():
        user = client.get_user()["user"]
        return {k: user.get(k) for k in ("id", "username", "email")}

    return lookup(client, "identity", "", fetch, refresh=refresh)


def workspace(client: ClickUpClient, workspace_id: str, required: tuple = ()) -> dict:
    """Cache only the selected workspace and member identifiers used for lookup."""

    def fetch():
        ws = next(
            (w for w in client.get_workspaces() if str(w["id"]) == str(workspace_id)),
            {},
        )
        members = [
            {k: m["user"].get(k) for k in ("id", "username", "email")}
            for m in (ws.get("members") or [])
            if m.get("user")
        ]
        return {"name": ws.get("name"), "members": members}

    def accept(ws):
        known = {
            (u.get(k) or "").casefold()
            for u in ws["members"]
            for k in ("email", "username")
        }
        return bool(ws.get("name")) and all(name in known for name in required)

    return lookup(client, "members", str(workspace_id), fetch, accept)


def statuses(
    client: ClickUpClient, kind: str, identifier: str, requested: Optional[str] = None
) -> list:
    """Use a list or space schema and refresh if the requested name is missing."""
    fetch = client.get_list_statuses if kind == "list" else client.get_space_statuses

    def accept(rows):
        return requested is None or any(
            s["status"].casefold() == requested.strip().casefold() for s in rows
        )

    return lookup(client, kind, str(identifier), lambda: fetch(identifier), accept)
