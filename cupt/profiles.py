"""Select one account for the entire CLI invocation and attribute remote writes."""

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

import click
import yaml

from cupt import __version__
from cupt.api import ClickUpClient
from cupt.config import ConfigManager, _selected_home, cupt_home
from cupt.errors import EXIT_AUTH, EXIT_INVALID_INPUT, fail
from cupt.i18n import _
from cupt.services.metadata import identity, workspace
from cupt.usage import configure_client
from cupt.utils import is_interactive

# Local state (including auth and logout) does not credit a ClickUp task action.
READ_COMMANDS = {
    "active",
    "auth",
    "config",
    "logout",
    "profiles",
    "usage",
    "start",
    "stop",
    "status",
    "attach get",
    "attach list",
    "context",
    "dep list",
    "field list",
    "list",
    "notes",
    "prefetch",
    "show",
    "statuses",
    "summary",
    "teams",
    "time status",
    "types",
}
WRITE_COMMANDS = {
    "add",
    "attach add",
    "dep add",
    "dep rm",
    "done",
    "edit",
    "field clear",
    "field set",
    "move",
    "note",
    "tag add",
    "tag remove",
    "time add",
    "time start",
    "time stop",
    "work",
}


def _profiles() -> Dict[str, Path]:
    home = Path.home()
    result = {}
    default = home / ".cupt"
    if (default / "config.yaml").is_file():
        result["default"] = default
    root = home / ".cupt-profiles"
    # Earlier skill examples used ~/.cupt-agent. Never let two directories
    # sharing a short name silently choose which account gets a write.
    candidates = [(p.name, p) for p in sorted(root.iterdir())] if root.is_dir() else []
    candidates.extend(
        (p.name.removeprefix(".cupt-"), p)
        for p in sorted(home.glob(".cupt-*"))
        if p != root
    )
    for name, folder in candidates:
        if not (folder / "config.yaml").is_file():
            continue
        if name == "default" or not name:
            result[str(folder)] = folder
        elif name in result:
            other = result.pop(name)
            result[str(other)] = other
            result[str(folder)] = folder
        else:
            result[name] = folder
    return result


def select_profile(ctx: click.Context, profile: Optional[str], quiet: bool) -> None:
    """Select before resolving any state or credentials, including short IDs."""
    explicit_home = os.environ.get("CUPT_HOME")
    if explicit_home:
        path = cupt_home()
        profile = next(
            (name for name, folder in _profiles().items() if folder == path), str(path)
        )
    elif profile:
        profiles = _profiles()
        if profile not in profiles or "/" in profile:
            fail(
                f"Unknown profile '{profile}' or conflicting name. Available profiles: {', '.join(profiles) or '(none)'}. Use CUPT_HOME for paths.",
                code=EXIT_AUTH,
            )
        token = _selected_home.set(profiles[profile])
        ctx.call_on_close(lambda: _selected_home.reset(token))
    ctx.meta["profile"] = profile
    ctx.meta["quiet"] = quiet


def _cached_user(folder: Path) -> str:
    try:
        config = ConfigManager(folder / "config.yaml")
        name = config.get("user.username") or "unknown user"
        return f"{name} ({config.get('user.user_id') or '?'})"
    except (OSError, yaml.YAMLError):
        return "unreadable config"


def check_write_profile() -> bool:
    """Refuse ambiguous scripted writes before authentication or any HTTP call."""
    ctx = click.get_current_context(silent=True)
    if ctx is None or "profile" not in ctx.meta:
        return False
    path = ctx.command.name
    if ctx.parent is not ctx.find_root():
        path = f"{ctx.parent.command.name} {path}"
    if (
        path not in WRITE_COMMANDS
        or ctx.params.get("dry_run")
        or (path == "work" and ctx.params.get("as_json"))
    ):
        return False
    if not ctx.meta["profile"] and not is_interactive():
        profiles = _profiles()
        if len(profiles) > 1:
            choices = "\n".join(
                f"  {name} → {_cached_user(folder)}"
                for name, folder in profiles.items()
            )
            fail(
                f"Several profiles exist. Choose one for writes (cached users):\n{choices}\nRe-run with --profile NAME or set CUPT_PROFILE.",
                code=EXIT_INVALID_INPUT,
            )
    return True


def attribute_writes(client: ClickUpClient) -> None:
    """Report the token's identity once, after the first successful mutation."""
    ctx = click.get_current_context()
    if ctx.meta["quiet"]:
        return
    try:
        user = identity(client)
        if not user.get("id") or not user.get("username"):
            raise ValueError("Incomplete ClickUp user identity")
        label = f"{user['username']} ({user['id']})"
    except Exception as exc:
        fail(f"Could not verify the write identity: {exc}", exc)
    client.identity = label
    profile = ctx.meta["profile"] or "default"

    def report():
        click.echo(f"cupt: acted as {label} [profile: {profile}]", err=True)
        client.on_write = None

    client.on_write = report


def describe_identity(
    client: ClickUpClient, config: ConfigManager, home: Path
) -> Dict[str, Any]:
    """Build the status and profile inventory identity from live ClickUp data."""
    user = identity(client, refresh=True)
    workspace_id = config.get("user.workspace_id")
    name = None
    if workspace_id:
        name = workspace(client, workspace_id)["name"] or _("Unknown")
    return {
        "user": {k: user.get(k) for k in ("id", "username", "email")},
        "workspace": {"id": workspace_id, "name": name},
        "config_home": str(home),
        "version": __version__,
    }


@click.command(name="profiles")
@click.option(
    "--json", "as_json", is_flag=True, help="List profile identities and errors as JSON"
)
def profiles_cmd(as_json: bool) -> None:
    """List profiles, their authenticated users and workspaces."""
    profiles = _profiles()
    if os.environ.get("CUPT_HOME") and cupt_home() not in profiles.values():
        profiles[str(cupt_home())] = cupt_home()
    rows = []
    for name, folder in profiles.items():
        row = {
            "name": name,
            "default": name == "default",
            "config_home": str(folder),
            "error": None,
        }
        config = ConfigManager(folder / "config.yaml")
        try:
            if not config.is_authenticated():
                row["error"] = "Not authenticated"
            else:
                client = ClickUpClient(config.get("auth.access_token"))
                configure_client(client, folder)
                row.update(describe_identity(client, config, folder))
        except (OSError, yaml.YAMLError, TypeError, KeyError):
            # Parser errors can include the offending line with its token.
            row["error"] = "Invalid profile configuration or identity"
        except Exception as exc:
            # A rejected Authorization header can appear verbatim in transport errors.
            status = re.match(r"HTTP [0-9]{3}\b", str(exc))
            row["error"] = status.group() if status else "Could not verify identity"
        rows.append(row)
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    for row in rows:
        label = row["name"] + (" (default)" if row["default"] else "")
        detail = row["error"]
        if not detail:
            user = row["user"]
            ws = row["workspace"]
            detail = f"{user['username']} ({user['id']}) {user['email']} — {ws['name']} ({ws['id']})"
        click.echo(f"{label}  {detail}")
