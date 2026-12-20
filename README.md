# CUPT — ClickUp Task Management CLI

CUPT stands for "ClickUP Terminal," a command-line interface for accessing your tasks in ClickUp from the terminal or via your favorite AI-based tool.

## Features
- **Verified changes** — `cupt move TASK review` validates the status on that list. `cupt edit TASK --due tomorrow` changes selected fields. Both check the saved task.
- **Compact reads** — `cupt show TASK --brief` and `cupt context TASK --brief` return compact JSON. Add `--notes` for comments.
- **Task listing** with deep paging, date filters, and subtask nesting (`↳`).
- **Tag and team filters** — `cupt list --tag ai_ready --team MattTech` scopes to exactly what you're working on.
- **Custom fields** — read and write them by name with `cupt field list|set|clear`, and query on them: `cupt list --field "Repo=astro-site" --sort size`. You never handle a field uuid.
- **Task types** — `cupt types` lists what a workspace defines (Person, Matter, milestone…), and `cupt list --type Task` keeps non-work records out of your queue.
- **Dependencies** — `cupt dep list <id>` reports what a task waits on and whether it's `blocked`, so automation can skip work whose blocker isn't done; `cupt dep add|rm` edits the links.
- **Hierarchical context** — `cupt context <id>` shows a task's parent and siblings.
- **Status-aware completion** — `cupt done` resolves the correct "closed" status per task's list automatically; `--dry-run` lets you preview before writing.
- **Stateful interactive UX** — `cupt list` shows a stable `#` column (1, 2, 3…) you can type instead of long ClickUp IDs. `cupt start <id>` sets a session active task so subsequent commands (`note`, `done`, `show`, `time start`) don't need an ID. Both features auto-hide when stdout is a pipe, so scripts and agents keep their stateless behavior.
- **Quick capture** — `cupt add "task name"` creates a new task in the active task's list (or your default list). `--parent this` / `--blocks this` link it to whatever you're working on.
- **Time tracking** — start/stop timers and add manual entries.
- **Notes** — quick comments and a list view per task.
- **Attachments** — list, download, and upload files on tasks.
- **Flexible auth** — OAuth or Personal API Token.
- **Offline support** — `cupt list` transparently caches what it just showed; `cupt show <id> --offline` works without a network. `cupt prefetch` populates the cache eagerly.
- **JSON for everything scriptable** — `list`, `show`, `context`, `notes`, `statuses`, `teams`, `types`, `summary`, `work`, `add`, `move`, `edit`, `profiles`, `status`, `field list`, and `dep list` all take `--json` for piping into `jq` or feeding an agent. The stateful helpers (`active`, `tags`, `time status`) stay human-only by design.
- **Agent skill bundled** — `skill/cupt-clickup/` is a portable SKILL.md that teaches Claude Code, OpenCode, Codex, and other agents how to drive cupt efficiently. See [For AI agents](#for-ai-agents) below.

## Installation

### Recommended: from PyPI via `pipx`

```bash
pipx install cupt
pipx upgrade cupt        # later, when a new version is published
```

`pipx` installs `cupt` in an isolated environment that's available globally — same convenience as a system package, no chance of conflicting with other Python projects. If you don't have `pipx`: `brew install pipx && pipx ensurepath`, or see <https://pipx.pypa.io/stable/installation/>.

Plain `pip install cupt` works too; `pipx` is just the friendlier default for CLI tools.

### From source (for development)

```bash
git clone https://github.com/newz2000/cupt.git
cd cupt
python -m venv venv && source venv/bin/activate
pip install -e .
```

To make a local checkout available system-wide: `pipx install --force .`

## Multiple ClickUp accounts

Use `cupt profiles` to see configured accounts and sign-in errors. Each account has its own token, workspace, caches, short IDs and active task. To set up and check a bot account, run

```bash
cupt profiles add bot
cupt profiles --json
cupt --profile bot status --json
export CUPT_PROFILE=bot
```

Choose **2** for a personal API token and paste it at the hidden prompt.
Choose **1** for OAuth. For remote OAuth, use `cupt profiles add bot --no-browser`.
Adding a profile leaves the current account selected and refuses to overwrite
an existing directory. The default account keeps `~/.cupt/config.yaml`.
The example creates `~/.cupt/profiles/bot/config.yaml`.

When selecting an account, the CLI checks a nonempty `CUPT_HOME` first,
then `--profile NAME`, then `CUPT_PROFILE`, then `~/.cupt` (named `default`).
An explicit home can point to any directory. Unset it to use named selection.
An unknown name exits 2 and lists available choices.

If you tested a pre-release layout, move each existing account directory
into `~/.cupt/profiles/` before using its name. Check that the destination
name is free first. The CLI only discovers named accounts in this location
and skips symlinked profile directories and configuration files.

**Migration for 1.2** — With multiple profiles, a non-interactive ClickUp write
without a selection exits 4 before any request. Set `CUPT_PROFILE=<name>` in
each script or pass a global option such as `cupt --profile bot note TASK "Ready"`.
Reads, dry runs and interactive use retain their defaults. A successful write
reports the account and profile on stderr once. Silence that line with
`--quiet` or `CUPT_QUIET=1`. On a 401 or 403, report the refused identity
and check access before retrying.

## Review and edit tasks

```bash
cupt statuses TASK --json
cupt move TASK review --dry-run
cupt move TASK review --note "Tests passed" --json
cupt edit TASK --name "Review findings" --assign me --due tomorrow --priority high
cupt edit TASK --description-file - < details.md
cupt add "Follow-up" --list LIST --description-file details.md
```

Use the review status defined on each list for agent handoff. Humans can
accept with `done`. The optional move note is sent only after verification.
Both add and edit take Markdown via `-d` or `--description-file`. Editing
replaces the entire description. Repeat `--assign` and `--unassign` with
user IDs, emails, unique display names or `me`. Clear fields with `--no-due`
and `--priority none`. See the [scripting contract](docs/agent-contract.md)
for read-back failures, exit codes and JSON examples.

## Tutorial

This walkthrough takes about five minutes and ends with you running real queries against your ClickUp workspace.

### 1. Authenticate

```bash
cupt auth
```

You'll be asked to pick OAuth or a Personal API Token. **For most users a Personal API Token is faster** — grab one from <https://app.clickup.com/settings/apps> (it starts with `pk_`) and paste it when prompted. OAuth is the right choice if you're sharing this install with a team.

#### Signing in on a remote machine

OAuth normally catches ClickUp's redirect on a local `http://localhost:4321` listener. When cupt runs over SSH that listener is on the *remote* host, while your browser's `localhost` is your laptop — so the redirect never arrives and the sign-in times out.

Two ways through, no port-forward required:

```bash
cupt auth --no-browser    # print the URL, paste the redirect back
```

Or start the normal flow and press **x** then Enter at the "Waiting for authentication" prompt to switch to pasting at any point. Either way you open the URL on whatever machine has a browser, approve, and copy the URL from the address bar — the page itself won't load, which is expected. cupt reads the code out of it and checks the `state` value exactly as it would on a real callback, so remote sign-in is no less protected than local.

Keep the app's redirect URL as `http://localhost:4321` regardless; it never has to resolve for the paste flow to work.

After auth, `cupt` automatically picks your first workspace as the default and you're ready to go:

```bash
cupt status        # confirm: shows your username and workspace
```

### 2. List your tasks

```bash
cupt list                       # tasks assigned to you, sorted by due date
cupt list --today               # just today
cupt list --overdue             # overdue, oldest first
cupt list --week                # the next seven days
cupt list --all                 # everyone's tasks in the workspace, not just yours
cupt list -n <N> --verbose      # cap to N rows, include assignee/estimate/tracked columns
```

The default view shows ID, status, due date, and name. Every row's ID is what you'll feed into the other commands.

### 3. Drill in on one task

```bash
cupt show <task-id>             # description, status, assignees, tags, list, folder
cupt show <task-id> --notes     # also include all comments
cupt context <task-id>          # parent + siblings/subtasks
```

### 4. Work through your day without retyping IDs

In an interactive terminal `cupt list` shows a `#` column with stable short IDs (1, 2, 3…) you can use anywhere a task ID is expected:

```
#    ID           Status       Due                Name
-----------------------------------------------------------------
1    868abc       open         2026-06-09 17:00   Fix login bug
2    868def       open         2026-06-10 17:00   Review onboarding doc
3    868ghi       open         —                  Reply to client
```

These numbers stay stable across sessions until the underlying task is closed (or moves out of your pending list). `cupt show 2`, `cupt note 2 "..."`, `cupt done 2` all work.

When you pick a task to focus on, mark it active:

```bash
cupt start 1                      # or `cupt start 868abc`
# every subsequent command falls back to this task when no ID is given:
cupt note "made progress on the auth flow"
cupt time start                   # optional — start a timer for it
cupt show                         # re-read the description without retyping
cupt done --note "shipping it"    # closes the task and clears active
```

`cupt active` shows the current active task; `cupt stop` clears it without closing the task (use this when you get interrupted). Every `cupt list` ends with a one-line footer reminding you what's active, so you can spot "wrong terminal" mistakes before they happen.

Mid-task you'll often realize a new task needs to exist. `cupt add` captures it without leaving the terminal:

```bash
cupt add "Migrate the legacy auth tokens"               # lands in the active task's list
cupt add "Subtask of what I'm doing" --parent this      # subtask of active
cupt add "Have to do this first" --blocks this          # active task now depends on this one
cupt add "Reply to legal" --due tomorrow --tag urgent   # with metadata
```

Pass an explicit ID instead of `this` (`--parent 868xyz` or `--parent 2`) to link to a different task. Without `--parent` or `--blocks`, the new task is a peer — no relationship — so capture stays fast when you just want to write something down.

**Hidden in scripts.** Short IDs, the active-task fallback, and the list footer all disappear when stdout is a pipe (or when `CUPT_INTERACTIVE=0` / `--no-interactive` is set). `cupt list | grep ...`, `cupt show abc --json`, and an agent calling `cupt add "..." --list <id> --json` all behave the way they did in 0.7.x — stateless and predictable.

### 5. Filter by tag and by team

ClickUp tags (`ai_ready`, `urgent`, `waiting`, etc.) and *teams* (what ClickUp calls user-groups in its UI, e.g. `MattTech`, `AI Agent`) are how you carve a busy workspace into something workable.

```bash
cupt list --tag <tag>                       # must have this tag
cupt list --tag <tag-a> --tag <tag-b>       # must have BOTH (AND)
cupt list --no-tag <tag>                    # must NOT have this tag

cupt teams                                  # discover team names and IDs
cupt list --team <team-name>                # only tasks assigned to that team
cupt list --team <team-a> --team <team-b>   # either team (OR)

cupt list --team <team> --tag <tag> --mine  # stack filters freely
```

`--mine` is on by default. Add `--all` (or omit `--mine`) to see the whole workspace.

`cupt list` returns up to 100 matches by default. Use `-n 250` for up to
250. The CLI checks for more matches and warns on stderr if results were
cut short. Team and custom-field filters can require many pages. Pair them
with a selective server-side filter such as `--tag ready` when appropriate.
Numeric `--sort` considers all matches before applying the limit.
See [request costs](docs/performance.md).

### 6. Mark tasks complete — safely

Different ClickUp lists carry different status names (one uses `Done`, another `Complete`, another `Resolved`). `cupt done` figures out the right one per task's list automatically. If you want to double-check before writing:

```bash
cupt statuses <task-id>           # show all statuses for the task's list,
                                  # marking the one that done would apply
cupt done <task-id> --dry-run     # preview the resolved status, no write
cupt done <task-id>               # do it
cupt done <task-id> --note "Shipped behind the AI_v2 flag"
```

### 7. Track time, take notes, attach files

```bash
cupt time start <task-id>         # start a timer
cupt time stop                    # stop the running timer
cupt time add <task-id> 1h30m     # log time after the fact

cupt note <task-id> "Talked to the client, they want the v2 layout"
cupt notes <task-id>              # list all comments

cupt attach list <task-id>
cupt attach add <task-id> <file>
cupt attach get <task-id> <selector>
```

### 8. Going offline

Text lists save the displayed rows for offline use. Neither text nor JSON lists fetch each task's details and comments. JSON leaves the previous list snapshot intact. Before going offline, choose how much to fetch.

```bash
cupt prefetch -n 5                # cache details and comments for five tasks
cupt list --offline               # later, on the plane
cupt show <task-id> --offline
```

For one task, run `cupt show <task-id> --notes` while online. A plain list snapshot only provides partial offline details.

#### Check request costs

```bash
cupt --stats list --json          # count on stderr, task JSON on stdout
cupt usage                        # today, past hour, past minute, top commands
cupt --profile bot usage --json   # this profile only, no network
```

The totals cover local cupt CLI REST attempts, including retries and uploads. Other tools, MCP activity and other machines are outside this count. cupt paces commands that share a token and reuses short-lived metadata. Run `cupt config --clear-cache` to refresh cached names and definitions early. This also removes offline task data. [Request costs and cache lifetimes](docs/performance.md) explain the details.

### 9. Focus with `cupt work`

When you want to work down a queue without re-running `cupt list`, use sequential focus mode:

```bash
cupt work --tag ai_ready
cupt work --today
cupt work --team MattTech --json   # inspect the queue without prompting
```

Interactive mode presents one task at a time and accepts `[w]ork`, `[s]kip`, `[d]one`, or `[q]uit`. Selecting work sets the active task and moves the running timer onto it — if a timer was already running on an earlier task, cupt stops it and says so, so the active task and the timer never disagree. Selecting done resolves the task's completion status per list and stops the timer only if it belongs to that task.

### 10. Pipe everything

`list`, `show`, `context`, `notes`, `statuses`, `teams`, `summary`, `work`, and
`add` all take `--json`:

```bash
cupt list --tag ai_ready --json | jq '.[] | .name'
cupt statuses <task-id> --json    # agent-friendly: target + all statuses
cupt list --json | head -5        # closing the pipe early is not an error
```

Failures exit non-zero and write nothing to stdout, so a broken pipeline is
distinguishable from an empty one — `cupt list --json` on an expired token
exits 5, not 0 with `[]`.

Shell completion snippets for bash, zsh, and fish live in `docs/shell-completion.md`. Agent JSON and exit-code contracts live in `docs/agent-contract.md`.

You now know enough to be productive. The command reference below is a quicker reminder once these basics are in muscle memory.

## Command reference

| Command | What it does |
|---|---|
| `cupt auth` / `cupt logout` / `cupt status [--json]` | Manage credentials and check current account/workspace. `--json` reports the user **id**, workspace, `config_home`, and version for scripts. Exits 2 when signed out. |
| `cupt config --workspace-id <id>` | Override the default workspace |
| `cupt teams` | List ClickUp teams (user-groups) in the workspace |
| `cupt types [--json]` | List task types available to `cupt list --type`. Includes the default `Task` type, which ClickUp's own API omits. |
| `cupt profiles add NAME [--no-browser]` | Sign in to a new named account interactively. |
| `cupt profiles [--json]` | Discover profiles, users, workspaces and errors. |
| `cupt move [<id>] STATUS [--note TEXT] [--dry-run] [--json]` | Change a list status by name. |
| `cupt edit <id> [options] [--json]` | Change name, Markdown description, assignees, due date or priority. |
| `cupt list [-n N] [--overdue\|--today\|--week] [--tag X] [--no-tag X] [--team X] [--status X] [--list X] [--type X] [--field N=V] [--sort N] [--mine\|--all] [--json] [--offline]` | List tasks with stackable filters. `--field` ANDs across distinct names; `--status`, `--list` and `--type` OR. `--sort` orders by a numeric custom field before `--limit`. Interactive sessions get a `#` short-ID column. |
| `cupt show [<id>] [--notes] [--brief] [--json] [--offline]` | Full task details. Falls back to the active task when no ID is given. |
| `cupt context [<id>] [--show-completed] [--brief] [--notes] [--json]` | Parent + sibling/subtask view. Falls back to active. |
| `cupt statuses <id> [--list] [--json]` | Show available statuses for a task's list (or pass `--list <list-id>`) |
| `cupt done [<id>] [--note "…"] [--dry-run]` | Mark complete; clears the active pointer on success. `--dry-run` previews the resolved status. |
| `cupt add "<name>" [--list X] [--parent <id\|this>] [--blocks <id\|this>] [-d "…"] [--description-file PATH] [--due …] [--tag X] [--json]` | Create a new task. Defaults: active task's list, you as assignee, no link. |
| `cupt start <id>` / `cupt stop` / `cupt active` | Set / clear / show the session's active task (interactive only). |
| `cupt work [--tag X] [--team X] [--today\|--overdue\|--week] [--json]` | Sequential focus mode: work, skip, complete, or quit one task at a time. |
| `cupt summary [--all] [--json]` | Daily due/overdue/completed/time summary. |
| `cupt tag add\|remove <id> <name>` | Tag management |
| `cupt field list <id> [--json]` / `cupt field set <id> "<name>" <value>` / `cupt field clear <id> "<name>"` | Custom fields, addressed by name. An unknown field or dropdown option exits 4 and lists the valid choices. |
| `cupt dep list <id> [--json]` / `cupt dep add\|rm <id> --waiting-on <other>` | Dependencies. `dep list --json` includes `blocked` for automated work selection. |
| `cupt time start [<id>]` / `cupt time stop` / `cupt time add [<id>] <dur>` / `cupt time status` | Time tracking. `start` and `add` fall back to the active task. |
| `cupt note [<id>] "<text>"` / `cupt notes [<id>] [--json]` | Add or list comments; both fall back to the active task. |
| `cupt attach list\|add\|get <id> [args]` | Attachment management |
| `cupt usage [--json]` | Read local request totals for the selected profile. Put `--stats` before a command for its cost. |
| `cupt prefetch` | Cache details for the current task set for offline use |
| Global: `--interactive` / `--no-interactive`, `--lang`, `CUPT_INTERACTIVE=1\|0`, `CUPT_LANG` | Force interactive (short IDs + active task) or stateless mode. Default: enabled when stdout is a TTY. |
| Global: `CUPT_HOME` | Directory holding config, caches, and state. Default `~/.cupt`. Set it per-shell to keep several ClickUp accounts apart — see [Multiple ClickUp accounts](#multiple-clickup-accounts). |

## Use as a Python library

`cupt` is usable as a dependency in your own Python code. Importing it does no I/O — no config directory is created, no network calls happen until you make one explicitly.

### Beta localization

`cupt` includes beta CLI localization catalogs for ClickUp's supported app
languages:

```bash
cupt --lang es_LA --help
CUPT_LANG=pt_BR cupt list --help
```

Available catalogs are `es_LA`, `es_ES`, `fr`, `de`, `it`, and `pt_BR`.
The `es`, `es-419`, and `es-LA` aliases resolve to Latin American Spanish;
`pt-BR` resolves to `pt_BR`.

The Spanish catalogs are AI-generated beta translations intended for feedback.
The French, German, Italian, and Brazilian Portuguese catalogs are present so
reviewers can work against the same `.pot` source and currently fall back to
English for most strings. Command names, flags, JSON keys, IDs, task content,
and low-level API error payloads stay literal so scripts remain stable and
troubleshooting stays searchable. Click's built-in help headings such as
`Usage`, `Options`, and `Commands` may still appear in English.

```python
from cupt import ClickUpClient, TaskService, APIError

client = ClickUpClient("pk_xxxxxxxxxxxxxxxx")  # personal API token
service = TaskService(client)

try:
    tasks = service.list_tasks(
        workspace_id="123456",
        tags=["urgent"],  # server-side filter
        include_closed=False,
    )
    urgent_billing = service.filter_by_tags(tasks, required=["urgent", "billing"])
    for t in urgent_billing:
        print(t["id"], t["name"])
except APIError as e:
    print(f"ClickUp request failed: {e}")
```

For agents that need to mark tasks complete across lists with diverging status names, use `TaskService.resolve_completion_status(task_id)` to discover the target status before writing. See `AGENTS.md` for the canonical pattern.

Public API surface (anything importable from `cupt` top-level):

| Symbol            | Purpose                                                  |
| ----------------- | -------------------------------------------------------- |
| `ClickUpClient`   | Thin HTTP wrapper around the ClickUp v2 REST API.        |
| `TaskService`     | List/filter/complete tasks; resolve parent names; resolve closed-status per list. |
| `TimeService`     | Start/stop timers, add time entries, fetch totals.       |
| `NoteService`     | Add and list task comments.                              |
| `CuptError`       | Base exception. All `cupt` errors subclass this.         |
| `APIError`        | HTTP failure, timeout, or invalid JSON from ClickUp.     |
| `AuthError`       | Missing or invalid credentials.                          |
| `ConfigError`     | Configuration is missing or malformed.                   |

Other modules (`cupt.config`, `cupt.context`, command modules) are internal to the CLI and may change between releases.

## For AI agents

`cupt` ships a portable agent skill (`skill/cupt-clickup/`) that teaches AI
agents — Claude Code, OpenCode, Codex, and any other tool that supports the
SKILL.md convention — how to use cupt efficiently. The skill is plain
markdown with YAML frontmatter, so the same files work across agents; only
the install path differs.

From the repository root, run the install line for your agent host.

```bash
# Claude Code (user-scope — available in every project)
mkdir -p ~/.claude/skills && cp -r skill/cupt-clickup ~/.claude/skills/

# Claude Code (project-scope — checked into the repo you're working in)
mkdir -p .claude/skills && cp -r skill/cupt-clickup .claude/skills/

# OpenCode (also reads from ~/.claude/skills, so the Claude install above
# works too — these are if you prefer OpenCode's native paths)
mkdir -p ~/.config/opencode/skills && cp -r skill/cupt-clickup ~/.config/opencode/skills/

# Codex (uses its own .agents path, does NOT read .claude/skills)
mkdir -p ~/.agents/skills && cp -r skill/cupt-clickup ~/.agents/skills/
```

The skill includes a pre-flight check (`cupt --version`, `cupt status`)
so agents detect a missing install or unauthenticated account and prompt
the user instead of failing silently. It does not attempt to install cupt
itself — that's a user action.

See `skill/cupt-clickup/examples.md` for the multi-step agent workflows
the skill teaches, including profile selection, queue filtering and review handoff.

## A note on naming: workspace vs. team

ClickUp's REST API still uses "team" for what its UI now calls "Workspace," and uses "group" for what its UI calls "Team." `cupt` follows the **current UI**:

- **Workspace** = the top-level container (`cupt config --workspace-id`).
- **Team** = a user-group within a workspace (`cupt list --team`, `cupt teams`).

If you're reading ClickUp's API docs and see `team_id`, that's the workspace ID. The CLI shields you from this.

## Testing

`cupt` is built with a focus on stability and testability.

- **Coverage**: CI enforces at least 80%.
- **Tests**: unit tests use `pytest` and mocks.

```bash
pytest --cov=cupt tests/
```

## Future Roadmap

Post-1.0 experiments are tracked in `PLAN.md`, including saved views, policy ingestion, and optional AI plugin ideas.

## Project Structure
- `cupt/` — package root
- `cupt/services/` — core business logic (TaskService, TimeService, NoteService)
- `cupt/api.py` — ClickUp API client wrapper
- `cupt/main.py` — CLI entry point
- `tests/` — unit tests

## Contributions
If you or your favorite AI tool want to make improvements, please submit a pull request. Read `AGENTS.md` before starting — it captures the project's conventions, known gotchas, and quality bar. Install the pre-commit hook (`pip install pre-commit && pre-commit install`) before committing.
