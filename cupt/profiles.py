"""Select one account for the entire CLI invocation and attribute remote writes."""

import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Dict, Optional

import click
import yaml

from cupt import __version__
from cupt.api import ClickUpClient
from cupt.auth import OAuthManager
from cupt.config import ConfigManager, _selected_home, cupt_home, cupt_root
from cupt.errors import EXIT_AUTH, EXIT_INVALID_INPUT, fail
from cupt.exceptions import APIError
from cupt.i18n import _, format_message
from cupt.services.metadata import identity, workspace
from cupt.usage import configure_client
from cupt.utils import is_interactive, print_success, print_warning

# Local state (including auth and logout) does not credit a ClickUp task action.
READ_COMMANDS = {
    "active",
    "auth",
    "config",
    "logout",
    "profiles",
    "profiles add",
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
    home = cupt_root()
    result = {}
    if (home / "config.yaml").is_file():
        result["default"] = home
    root = home / "profiles"
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            config = folder / "config.yaml"
            if (
                folder.name.casefold() != "default"
                and not folder.is_symlink()
                and not config.is_symlink()
                and config.is_file()
            ):
                result[folder.name] = folder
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
                f"Unknown profile '{profile}'. Available profiles: {', '.join(profiles) or '(none)'}. Use CUPT_HOME for paths.",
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


@click.group(name="profiles", invoke_without_command=True)
@click.option(
    "--json", "as_json", is_flag=True, help="List profile identities and errors as JSON"
)
@click.pass_context
def profiles_cmd(ctx: click.Context, as_json: bool) -> None:
    """List profiles, their authenticated users and workspaces."""
    if ctx.invoked_subcommand is not None:
        if as_json:
            ctx.fail("--json applies only to the profile list.")
        return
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


def authenticate(config: ConfigManager, no_browser: bool) -> None:
    """Sign in to the supplied account, independently of ambient profile selection."""
    # Check if already has personal token
    existing_token = config.get("auth.access_token")
    if existing_token and existing_token.startswith("pk_"):
        print_success(_("Already authenticated with Personal API Token"))
        return

    # Ask user which method to use
    click.echo(_("Choose authentication method:"))
    click.echo(_("1. OAuth (recommended for teams)"))
    click.echo(_("2. Personal API Token (simpler, individual use)"))
    choice = click.prompt(
        _("Enter choice (1 or 2)"), type=click.IntRange(1, 2), default=1
    )

    if choice == 2:
        # Personal API Token method
        click.echo("\n" + _("To get your Personal API Token:"))
        click.echo(_("1. Go to: https://app.clickup.com/settings/apps"))
        click.echo(_("2. Copy your Personal API Token (starts with 'pk_')"))
        click.echo()

        api_token = click.prompt(
            _("Enter your Personal API Token"), hide_input=True, type=str
        )

        if not api_token.startswith("pk_"):
            fail(_("Personal API tokens should start with 'pk_'"), code=EXIT_AUTH)

    else:
        # OAuth method
        click.echo(
            "\n"
            + _("To authenticate with ClickUp, you'll need to create an OAuth app:")
        )
        click.echo(_("1. Go to: https://app.clickup.com/settings/apps"))
        click.echo(_("2. Open the 'ClickUp API Settings' tab at the top"))
        click.echo(_("3. Click 'Create an App'"))
        click.echo(_("4. Set redirect URL to: http://localhost:4321"))
        click.echo(_("   (keep this exact value even when running cupt over SSH)"))
        click.echo(_("5. Copy your Client ID and Client Secret"))
        click.echo()

        client_id = click.prompt(_("Enter your ClickUp Client ID"), type=str)
        client_secret = click.prompt(
            _("Enter your ClickUp Client Secret"), hide_input=True, type=str
        )

        if not client_id or not client_secret:
            fail(_("Client ID and Client Secret are required"), code=EXIT_AUTH)

        # Start OAuth flow
        oauth_manager = OAuthManager(client_id, client_secret, config=config)
        tokens = oauth_manager.start_oauth_flow(no_browser=no_browser)

        if not tokens:
            fail(_("Authentication failed"), code=EXIT_AUTH)
        api_token = tokens["access_token"]

    try:
        client = ClickUpClient(api_token)
        configure_client(client, config.config_dir)
        user = client.get_user().get("user") or {}
        if not user.get("id") or not user.get("username"):
            raise APIError("Incomplete ClickUp user identity")
        workspaces = client.get_workspaces()
        if workspaces and not workspaces[0].get("id"):
            raise APIError("Incomplete ClickUp workspace identity")
    except Exception as exc:
        # A rejected token or malformed header can be included in a server error.
        status = re.match(r"HTTP [0-9]{3}\b", str(exc))
        detail = status.group() if status else "Could not verify credentials"
        fail(format_message("Failed to get user info: {error}", error=detail), exc)
    if choice == 2:
        config.set("auth.access_token", api_token)
        print_success(_("Authenticated with Personal API Token"))
    config.set("user.user_id", user["id"])
    config.set("user.username", user["username"])
    print_success(
        format_message("Authenticated as {username}", username=user["username"])
    )
    if workspaces:
        config.set("user.workspace_id", workspaces[0]["id"])
        print_success(
            format_message(
                "Default workspace: {workspace}",
                workspace=workspaces[0].get("name") or workspaces[0]["id"],
            )
        )
    else:
        print_warning(_("No workspaces found - you may need to join one in ClickUp"))


@profiles_cmd.command("add")
@click.argument("name")
@click.option(
    "--no-browser",
    is_flag=True,
    help="Skip the browser and paste the redirect URL (for remote/SSH sessions)",
)
def add_profile(name: str, no_browser: bool) -> None:
    """Create a named profile with a personal API token or OAuth."""
    if name.casefold() == "default" or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]*", name
    ):
        fail(
            "Choose a name other than 'default'. Start with a letter or digit and use letters, digits, dots, underscores or hyphens.",
            code=EXIT_INVALID_INPUT,
        )
    root = cupt_root() / "profiles"
    destination = root / name
    conflict = (
        f"Profile directory '{name}' already exists. Run cupt profiles to check it."
    )
    if destination.exists() or destination.is_symlink():
        fail(conflict, code=EXIT_INVALID_INPUT)
    if not is_interactive():
        fail(
            "Adding a profile requires an interactive terminal.",
            code=EXIT_INVALID_INPUT,
        )
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Keep unfinished sign-ins out of discovery, including OAuth's early token write.
        with TemporaryDirectory(dir=cupt_root(), prefix=".adding-") as staging:
            folder = Path(staging)
            authenticate(ConfigManager(folder / "config.yaml"), no_browser)
            # Reserve the name atomically even if another command started during login.
            # Publish config.yaml last so discovery sees only completed profiles.
            try:
                destination.mkdir(mode=0o700)
            except FileExistsError:
                fail(conflict, code=EXIT_INVALID_INPUT)
            for entry in sorted(
                folder.iterdir(), key=lambda item: item.name == "config.yaml"
            ):
                entry.rename(destination / entry.name)
    except OSError as exc:
        fail(f"Could not create profile '{name}': {exc}", exc)
    print_success(
        format_message(
            "Created profile {name}. Use cupt --profile {name} status to check it.",
            name=name,
        )
    )
