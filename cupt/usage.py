"""Local command-level REST accounting and CLI instrumentation."""

import hashlib
import json
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from time import time
from typing import Optional

import click

from cupt.api import ClickUpClient
from cupt.config import cupt_home
from cupt.errors import fail
from cupt.services.metadata import MetadataCache
from cupt.storage import transaction

_TABLE = """CREATE TABLE IF NOT EXISTS usage (
    second INTEGER, command TEXT, attempts INTEGER, PRIMARY KEY (second,command))"""


def _record(home: Path, command: str) -> None:
    with transaction(home / "usage.sqlite3") as db:
        now = int(time())
        db.execute(_TABLE)
        db.execute("DELETE FROM usage WHERE second<=?", (now - 172800,))
        db.execute(
            "INSERT INTO usage VALUES (?,?,1) ON CONFLICT(second,command) DO UPDATE SET attempts=attempts+1",
            (now, command),
        )


def _summary(home: Path) -> dict:
    now = int(time())
    midnight = int(
        datetime.fromtimestamp(now)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    result = {"today": 0, "last_hour": 0, "last_minute": 0, "by_command": {}}
    path = home / "usage.sqlite3"
    if not path.exists():
        return result
    with transaction(path) as db:
        db.execute(_TABLE)
        rows = db.execute(
            """SELECT command,
            SUM(CASE WHEN second>=? THEN attempts ELSE 0 END) AS today,
            SUM(CASE WHEN second>? THEN attempts ELSE 0 END),
            SUM(CASE WHEN second>? THEN attempts ELSE 0 END)
            FROM usage WHERE second BETWEEN ? AND ?
            GROUP BY command ORDER BY today DESC,command""",
            (midnight, now - 3600, now - 60, min(midnight, now - 3600), now),
        )
        for command, today, hour, minute in rows:
            result["today"] += today
            result["last_hour"] += hour
            result["last_minute"] += minute
            if today:
                result["by_command"][command] = today
    return result


class _Stats:
    def __init__(self):
        self.calls = 0
        self.lock = threading.Lock()
        self.warned = False

    def record(self, home, command):
        with self.lock:
            self.calls += 1
            try:
                _record(home, command)
            except (OSError, sqlite3.Error):
                if not self.warned:
                    logging.getLogger(__name__).warning(
                        "Local request accounting unavailable"
                    )
                    self.warned = True


def start_stats(ctx: click.Context, show: bool) -> None:
    """Share one invocation counter across clients, workers and profile checks."""
    stats = ctx.meta["stats"] = _Stats()
    if show:

        def report():
            unit = "request" if stats.calls == 1 else "requests"
            click.echo(f"cupt: {stats.calls} API {unit}", err=True)

        ctx.call_on_close(report)


def configure_client(client: ClickUpClient, home: Optional[Path] = None) -> None:
    """Bind the selected home and command before dispatching to worker threads."""
    ctx = click.get_current_context(silent=True)
    if (
        ctx is None
        or "stats" not in ctx.meta
        or not isinstance(client.access_token, str)
    ):
        return
    command = ctx.command.name
    if ctx.parent is not ctx.find_root():
        command = f"{ctx.parent.command.name} {command}"
    stats = ctx.meta["stats"]
    folder = home or cupt_home()
    credential = hashlib.sha256(client.access_token.encode()).hexdigest()
    client.metadata_cache = MetadataCache(folder, credential)
    client.on_attempt = lambda: stats.record(folder, command)
    client.limiter.share(credential)


@click.command(name="usage")
@click.option(
    "--json", "as_json", is_flag=True, help="Print local request counts as JSON"
)
def usage_cmd(as_json: bool) -> None:
    """Show this profile's local API requests without contacting ClickUp."""
    try:
        data = _summary(cupt_home())
    except (OSError, sqlite3.Error) as exc:
        fail("Cannot read local request history.", exc)
    data["profile"] = click.get_current_context().meta.get("profile") or "default"
    if as_json:
        click.echo(json.dumps(data))
        return
    click.echo(f"Profile: {data['profile']}")
    for label, key in (
        ("Today", "today"),
        ("Last hour", "last_hour"),
        ("Last minute", "last_minute"),
    ):
        click.echo(f"{label}: {data[key]}")
    if data["by_command"]:
        click.echo("Requests by command today:")
        for name, count in data["by_command"].items():
            click.echo(f"  {name:<20} {count}")
