"""
Main CLI interface for CUPT
"""

import logging
import signal
import sys

import click

from cupt import __version__
from cupt.active import active_cmd, start_cmd, stop_cmd
from cupt.add import add_cmd
from cupt.api import ClickUpClient
from cupt.attachments import attach_group
from cupt.auth import OAuthManager
from cupt.config import ConfigManager, cupt_home
from cupt.context import get_client_context, identity_label
from cupt.dependencies import dep_group
from cupt.edits import edit_cmd, move_cmd
from cupt.errors import EXIT_AUTH, fail
from cupt.fields import field_group
from cupt.i18n import _, configure_language, format_message, translate_click_metadata
from cupt.notes import add_note, list_notes
from cupt.profiles import describe_identity, profiles_cmd, select_profile
from cupt.services.metadata import lookup
from cupt.summary import summary_cmd
from cupt.tags import tag_group
from cupt.task_types import types_cmd
from cupt.tasks import (
    complete_task_cmd,
    context_cmd,
    list_tasks_cmd,
    prefetch_cmd,
    show_task_cmd,
    statuses_cmd,
)
from cupt.time_tracker import time_group
from cupt.usage import configure_client, start_stats, usage_cmd
from cupt.utils import (
    print_error,
    print_success,
    print_warning,
    set_interactive_override,
)
from cupt.work import work_cmd


def _set_interactive_callback(ctx, param, value):
    """Translate --interactive / --no-interactive into the global override."""
    if value is True:
        set_interactive_override(True)
    elif value is False:
        set_interactive_override(False)
    if value is not None:
        ctx.call_on_close(lambda: set_interactive_override(None))
    return value


def _set_language_callback(ctx, param, value):
    """Configure translations before Click renders command help."""
    configure_language(value)
    translate_click_metadata(ctx.find_root().command)
    return value


class CuptGroup(click.Group):
    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        """Suggest the canonical names for common guesses."""
        suggestion = {"comments": "notes", "get": "show"}.get(cmd_name)
        if suggestion:
            ctx.fail(f"No such command '{cmd_name}'. Try 'cupt {suggestion}'.")
        return super().get_command(ctx, cmd_name)


@click.group(
    cls=CuptGroup,
    epilog="""\b
Common agent commands
  cupt profiles                         Find your account
  cupt show TASK --brief                Read a task
  cupt notes TASK --json                Read comments
  cupt --profile bot note TASK 'Ready'  Add a comment
  cupt statuses TASK                    Check status names
  cupt --profile bot move TASK review   Request review
  cupt --profile bot edit TASK --due tomorrow
""",
)
@click.option(
    "--profile",
    envvar="CUPT_PROFILE",
    help="Select a named account (CUPT_HOME overrides --profile and CUPT_PROFILE)",
)
@click.option(
    "--quiet",
    is_flag=True,
    envvar="CUPT_QUIET",
    help="Suppress write identity notices (CUPT_QUIET=1)",
)
@click.option(
    "--stats", is_flag=True, help="Report this command's API request count on stderr"
)
@click.version_option(version=__version__)
@click.option(
    "--debug",
    is_flag=True,
    envvar="CUPT_DEBUG",
    help="Enable debug logging",
    is_eager=True,
    expose_value=False,
    callback=lambda ctx, param, val: (
        logging.basicConfig(
            level=logging.DEBUG, format="%(name)s %(levelname)s %(message)s"
        )
        if val
        else None
    ),
)
@click.option(
    "--lang",
    envvar="CUPT_LANG",
    help="Language code for CLI messages (for example: en, es).",
    is_eager=True,
    expose_value=False,
    callback=_set_language_callback,
)
@click.option(
    "--interactive/--no-interactive",
    default=None,
    is_eager=True,
    expose_value=False,
    callback=_set_interactive_callback,
    help=(
        "Force interactive (short IDs + active task) or non-interactive mode. "
        "Default: enabled when stdout is a TTY."
    ),
)
@click.pass_context
def cli(ctx: click.Context, profile: str | None, quiet: bool, stats: bool) -> None:
    """CUPT - ClickUp Task Management CLI"""
    start_stats(ctx, stats)
    select_profile(ctx, profile, quiet)
    # Python ignores SIGPIPE and turns a closed stdout into BrokenPipeError,
    # which the command handlers then report as a failure — so the documented
    # `cupt list --json | jq` and `| head` idioms printed an error and exited
    # non-zero. Restore the default so cupt dies quietly like any other filter.
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)


@cli.command()
@click.option(
    "--no-browser",
    is_flag=True,
    help="Skip the browser and paste the redirect URL (for remote/SSH sessions)",
)
def auth(no_browser):
    """Authenticate with ClickUp using OAuth"""
    config = ConfigManager()

    # Check if already has personal token
    existing_token = config.get("auth.access_token")
    if existing_token and existing_token.startswith("pk_"):
        print_success(_("Already authenticated with Personal API Token"))
        return

    # Ask user which method to use
    click.echo(_("Choose authentication method:"))
    click.echo(_("1. OAuth (recommended for teams)"))
    click.echo(_("2. Personal API Token (simpler, individual use)"))
    choice = click.prompt(_("Enter choice (1 or 2)"), type=int, default=1)

    if choice == 2:
        # Personal API Token method
        click.echo("\n" + _("To get your Personal API Token:"))
        click.echo(_("1. Go to: https://app.clickup.com/settings/apps"))
        click.echo(_("2. Copy your Personal API Token (starts with 'pk_')"))
        click.echo()

        api_token = click.prompt(
            _("Enter your Personal API Token"), hide_input=True, type=str
        )

        if not api_token:
            print_error(_("API Token is required"))
            sys.exit(1)

        if not api_token.startswith("pk_"):
            print_error(_("Personal API tokens should start with 'pk_'"))
            sys.exit(1)

        # Store token
        config.set("auth.access_token", api_token)
        print_success(_("Authenticated with Personal API Token"))

        # Try to get user info
        try:
            client = ClickUpClient(api_token)
            configure_client(client)
            user_info = client.get_user()
            workspaces = client.get_workspaces()

            if workspaces:
                config.set("user.workspace_id", workspaces[0]["id"])
                config.set("user.user_id", user_info["user"]["id"])
                config.set("user.username", user_info["user"]["username"])
                print_success(
                    format_message(
                        "Authenticated as {username}",
                        username=user_info["user"]["username"],
                    )
                )
                print_success(
                    format_message(
                        "Default workspace: {workspace}",
                        workspace=workspaces[0]["name"],
                    )
                )

        except Exception as e:
            fail(format_message("Failed to get user info: {error}", error=e), e)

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
            print_error(_("Client ID and Client Secret are required"))
            sys.exit(1)

        # Start OAuth flow
        oauth_manager = OAuthManager(client_id, client_secret, config=config)
        tokens = oauth_manager.start_oauth_flow(no_browser=no_browser)

        if tokens:
            # Get user info to populate team/user data
            try:
                client = ClickUpClient(tokens["access_token"])
                configure_client(client)
                user_info = client.get_user()
                workspaces = client.get_workspaces()

                if workspaces:
                    # Set first workspace as default
                    config.set("user.workspace_id", workspaces[0]["id"])
                    config.set("user.user_id", user_info["user"]["id"])
                    config.set("user.username", user_info["user"]["username"])

                    print_success(
                        format_message(
                            "Authenticated as {username}",
                            username=user_info["user"]["username"],
                        )
                    )
                    print_success(
                        format_message(
                            "Default workspace: {workspace}",
                            workspace=workspaces[0]["name"],
                        )
                    )
                else:
                    print_warning(
                        _("No workspaces found - you may need to join one in ClickUp")
                    )

            except Exception as e:
                fail(format_message("Failed to get user info: {error}", error=e), e)
        else:
            print_error(_("Authentication failed"))


@cli.command()
def logout():
    """Clear authentication data"""
    # Empty client_id/secret because we only want logout() to clear stored tokens.
    oauth_manager = OAuthManager("", "")
    oauth_manager.logout()


@cli.command()
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Output identity and profile as JSON (pipeable)",
)
def status(as_json):
    """Show authentication status and user info"""
    import json as _json

    config = ConfigManager()

    if not config.is_authenticated():
        # Not being signed in is a configuration failure, not a quiet success:
        # a script that treats it as "no data" acts as nobody at all.
        fail(
            _("Not authenticated. Run 'cupt auth' to authenticate."),
            code=EXIT_AUTH,
        )

    try:
        client = ClickUpClient(
            config.get("auth.access_token"), identity=identity_label(config)
        )
        configure_client(client)
        identity = describe_identity(client, config, cupt_home())
        if as_json:
            click.echo(_json.dumps(identity, indent=2))
            return
        workspace_name = identity["workspace"]["name"] or _("Not set")
        print_success(
            format_message(
                "Authenticated as: {username}",
                username=identity["user"]["username"],
            )
        )
        print_success(
            format_message("Workspace: {workspace}", workspace=workspace_name)
        )

    except Exception as e:
        fail(format_message("Failed to get status: {error}", error=e), e)


@cli.command()
@click.option("--workspace-id", help="Override workspace ID")
@click.option("--json", "as_json", is_flag=True, help="Output raw team data as JSON")
def teams(workspace_id, as_json):
    """List ClickUp teams (user-groups) in the workspace.

    Note: ClickUp calls user-groups "teams" in its UI; the underlying
    REST URL is `/group` for historical reasons.
    """
    import json as _json

    # --workspace-id may supply the workspace, so don't require a configured
    # one up front — but go through the shared guard so an unauthenticated
    # `cupt teams` exits 2 like every other command rather than warning and
    # reporting success.
    _config, client, default_workspace = get_client_context(need_workspace=False)
    ws_id = workspace_id or default_workspace
    if not ws_id:
        fail(
            _("Workspace ID not set. Run 'cupt config --workspace-id <id>' first."),
            code=EXIT_AUTH,
        )

    try:
        team_list = lookup(client, "teams", ws_id, lambda: client.get_teams(ws_id))
    except Exception as e:
        fail(format_message("Failed to fetch teams: {error}", error=e), e)

    if as_json:
        click.echo(_json.dumps(team_list, indent=2))
        return

    if not team_list:
        print_warning(_("No teams found in this workspace."))
        return

    click.echo(f"\n{_('ID'):<14} {_('Members'):<8} {_('Name')}")
    click.echo("-" * 60)
    for t in team_list:
        tid = t.get("id", "?")
        name = t.get("name", "?")
        members = len(t.get("members") or [])
        click.echo(f"{tid:<14} {members:<8} {name}")


@cli.command()
@click.option("--workspace-id", help="Set default workspace ID")
@click.option("--default-list", help="Set default list ID")
@click.option("--api-token", help="Set Personal API Token (starts with pk_)")
@click.option(
    "--clear-cache", is_flag=True, help="Clear cached names, task data and metadata"
)
@click.option("--show", is_flag=True, help="Show current configuration")
def config(workspace_id, default_list, api_token, clear_cache, show):
    """Manage configuration"""
    config_manager = ConfigManager()

    if clear_cache:
        config_manager.clear_cache()
        print_success(_("Persistent cache cleared"))
        return

    if show:
        click.echo(_("Current configuration:"))
        click.echo(
            f"  {_('Workspace ID')}: "
            f"{config_manager.get('user.workspace_id', _('Not set'))}"
        )
        click.echo(
            f"  {_('Default List ID')}: "
            f"{config_manager.get('user.default_list_id', _('Not set'))}"
        )
        click.echo(
            f"  {_('User ID')}: {config_manager.get('user.user_id', _('Not set'))}"
        )
        click.echo(
            f"  {_('Authenticated')}: "
            f"{_('Yes') if config_manager.is_authenticated() else _('No')}"
        )

        # Show if using personal token
        token = config_manager.get("auth.access_token")
        if token and token.startswith("pk_"):
            click.echo(f"  {_('Auth Method')}: {_('Personal API Token')}")
        else:
            click.echo(f"  {_('Auth Method')}: {_('OAuth')}")
        return

    if api_token:
        config_manager.set("auth.access_token", api_token)
        print_success(_("Personal API Token set"))

    if workspace_id:
        config_manager.set("user.workspace_id", workspace_id)
        print_success(
            format_message(
                "Workspace ID set to: {workspace_id}", workspace_id=workspace_id
            )
        )

    if default_list:
        config_manager.set("user.default_list_id", default_list)
        print_success(
            format_message("Default list ID set to: {list_id}", list_id=default_list)
        )

    if not workspace_id and not default_list and not api_token and not show:
        click.echo(click.get_current_context().get_help())


# Add commands
cli.add_command(list_tasks_cmd)
cli.add_command(show_task_cmd)
cli.add_command(complete_task_cmd)
cli.add_command(context_cmd)
cli.add_command(prefetch_cmd)
cli.add_command(statuses_cmd)
cli.add_command(types_cmd)

cli.add_command(time_group)
cli.add_command(tag_group)
cli.add_command(field_group)
cli.add_command(dep_group)
cli.add_command(attach_group)

cli.add_command(add_note)
cli.add_command(list_notes)
cli.add_command(summary_cmd)
cli.add_command(work_cmd)

cli.add_command(start_cmd)
cli.add_command(stop_cmd)
cli.add_command(active_cmd)
cli.add_command(add_cmd)
cli.add_command(move_cmd)
cli.add_command(profiles_cmd)
cli.add_command(usage_cmd)
cli.add_command(edit_cmd)

if __name__ == "__main__":
    cli()
